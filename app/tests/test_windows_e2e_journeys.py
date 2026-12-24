"""Windows IADE 蓝图 v2 D2 · T-02：三条核心 journey 的端到端断言（真 core + CLI，不 mock core）。

1) 新单 → 交付表 → 输入 → 做法 → 运行 → 产物 → 交付打包/回执（并注入交付前输入被改的零写失败点）；
2) 从目标倒推 → 候选 → 确认/建单 → can-build 阻断提示 → 补齐交付单元 → 再预检通过；
3) 导入旧 IADE → 本机 Ed25519 签名 receipt → 校验/失配提示 → 从备份回滚（精确回到基线）。

复用 app/fixtures/recipe_card 的 spec/graph 与既有 can-build/order/delivery-receipt/IADE op 语义；
只新增本文件，不改现有测试、thresholds、app/windows/src 或 core。
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from conftest import REPO, run_cli, run_core_raw

AT = "2026-12-23T10:00:00+08:00"
AT2 = "2026-12-23T10:05:00+08:00"
AT3 = "2026-12-23T12:02:00+08:00"


# --------------------------------------------------------------------------- helpers


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tree(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _cli(*args: str):
    return run_cli("--json", *args).envelope()


def _ok(*args: str) -> dict:
    env = _cli(*args)
    assert env["exit"] == 0 and env["ok"] is True, (args, env)
    return env["result"]


def _err(*args: str, code: str) -> dict:
    env = _cli(*args)
    assert env["ok"] is False and env.get("error"), (args, env)
    err = env["error"]
    assert err["code"] == code, (args, code, err)
    assert err.get("message") and err.get("fix"), err
    return env


def _core_call(core: Path, op: str, req: dict) -> dict:
    code, stdout, stderr = run_core_raw(core, op, req)
    assert stdout.strip(), (op, code, stderr[:500])
    env = json.loads(stdout.decode("utf-8"))
    assert env["exit"] == code, (op, env["exit"], code)
    return env


def _core_ok(core: Path, op: str, req: dict) -> dict:
    env = _core_call(core, op, req)
    assert env["ok"] is True and env["exit"] == 0, (op, env)
    return env["result"]


def _core_err(core: Path, op: str, req: dict, code: str) -> dict:
    env = _core_call(core, op, req)
    assert env["ok"] is False, (op, env)
    err = env["error"]
    assert err["code"] == code, (op, code, err)
    assert err.get("message") and err.get("fix"), err
    return env


# --------------------------------------------------------------------------- shared journey assets


def _journey_spec() -> dict:
    """复用 recipe_card spec 夹具；assemble 校验要求显式 references=[]。"""
    spec = _load(REPO / "app" / "fixtures" / "recipe_card" / "spec.json")
    spec["references"] = []
    return spec


def _journey_graph() -> dict:
    return _load(REPO / "app" / "fixtures" / "recipe_card" / "graph.json")


def _journey_recipe(spec: dict, graph: dict) -> dict:
    from nf_app.canonical import digest as digest_value

    return {
        "schema": "nf-recipe/1",
        "id": "rcp-journey",
        "version": "1.0.0",
        "title": "蓝图 D2 E2E 做法",
        "form": "longform",
        "refs": {
            "pack": {"id": "demo-pack", "version": "1.0.0", "tree": "c" * 64},
            "graph": {"id": "demo-graph", "version": "1.0.0", "digest": digest_value(graph)},
            "spec": {"id": "demo-spec", "version": "1.0.0", "digest": digest_value(spec)},
            "modules": [{"id": "mod-setting", "version": "1.0.0", "digest": "a" * 64}],
            "assets": [],
        },
        "output_presets": ["md-default"],
    }


def _journey_assets(tmp_path: Path, root: Path) -> dict:
    """spec/graph/recipe 写到 tmp 与 root/recipes；返回 digest 与路径。"""
    from nf_app.canonical import digest as digest_value

    spec = _journey_spec()
    graph = _journey_graph()
    recipe = _journey_recipe(spec, graph)
    rdig = digest_value(recipe)
    (root / "recipes").mkdir(parents=True, exist_ok=True)
    recipe_path = _write(root / "recipes" / "rcp-journey.json", recipe)
    return {
        "spec": spec,
        "graph": graph,
        "recipe": recipe,
        "recipe_digest": rdig,
        "recipe_path": recipe_path,
        "spec_path": _write(tmp_path / "spec.json", spec),
        "graph_path": _write(tmp_path / "graph.json", graph),
    }


def _journey_plan() -> dict:
    from nf_app.canonical import digest as digest_value

    plan = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                   "module": "mod-setting", "weight": 100, "inputs": ["SLT-01", "SLT-02"],
                   "outputs": ["SLT-01", "SLT-02"], "inputs_digest": "a" * 64}],
        "modules": [{"id": "mod-setting", "version": "1.0.0"}],
        "assets": [],
        "slots": ["SLT-01", "SLT-02"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
    }
    plan["digest"] = digest_value(plan)
    return plan


BRIEF_TEXT = "角色：一位把复杂工序讲明白的编辑。\n"
NOTES_TEXT = "地点：一张可以逐项验收的交付表。\n"


def _input_files(root: Path) -> tuple[bytes, bytes, list[dict]]:
    brief_b = BRIEF_TEXT.encode("utf-8")
    notes_b = NOTES_TEXT.encode("utf-8")
    (root / "brief.txt").write_bytes(brief_b)
    (root / "notes.md").write_bytes(notes_b)
    inputs = [
        {"slot": "SLT-01", "uri": "brief.txt", "digest": _sha(brief_b), "kind": "file"},
        {"slot": "SLT-02", "uri": "notes.md", "digest": _sha(notes_b), "kind": "text"},
    ]
    return brief_b, notes_b, inputs


# --------------------------------------------------------------------------- journey 1


def test_journey1_new_order_to_delivery_receipt(core: Path, tmp_path: Path):
    """新单 → 交付表 → 输入 → 做法 → 运行 → 产物 → 复现打包 → 交付回执。

    中途注入失败点：release 后改坏输入文件 → order run 在写 run_dir 之前 NF-FPR-007 零写；
    恢复输入后继续走完 happy（真实 assemble-run 产物 → bundle verify → delivery-receipt verify）。
    """
    root = tmp_path / "root"
    root.mkdir()
    fx = _journey_assets(tmp_path, root)
    brief_b, notes_b, inputs = _input_files(root)
    oid = "po_journey-0001"

    # 1) 新单：选择已注册交付形态 longform（形态快照归档进单）
    patch = {
        "inputs": inputs,
        "recipe": {"id": "rcp-journey", "version": "1.0.0", "digest": fx["recipe_digest"]},
        "parameters": {},
        "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}],
        "gates": [],
    }
    new = _ok("order", "new", "--root", str(root), "--id", oid, "--title", "D2 T-02 journey1",
              "--from", str(_write(tmp_path / "patch.json", patch)), "--form", "longform", "--at", AT)
    order = new["order"]
    assert order["state"] == "draft" and order["schema"] == "nf-production-order/1"
    assert order["delivery_form"]["id"] == "longform" and order["delivery_form"]["version"] == "1.0.0"
    assert order["recipe"]["digest"] == fx["recipe_digest"]

    # 2) 交付表：注册表里的 form_digest 与单上归档一致；交付单元/格式校验通过
    form = _ok("form", "show", "longform", "--root", str(root))["form"]
    assert form["form_digest"] == order["delivery_form"]["form_digest"]
    delivery_units = _write(tmp_path / "delivery-units.json",
                            {"units": ["title", "lead", "body", "sources"], "formats": ["md"]})
    checked = _ok("form", "check", "--root", str(root), "--form", "longform",
                  "--delivery", str(delivery_units))
    assert checked["passed"] is True and checked["issues"] == []
    assert checked["form_digest"] == form["form_digest"]

    # 3) 输入：draft 上绑定真实文件 + digest；input-lock 复算真实内容
    lock = _ok("input-lock", "build", oid, "--root", str(root))
    assert lock["schema"] == "nf-input-fingerprint-lock/1"
    assert [e["slot"] for e in lock["entries"]] == ["SLT-01", "SLT-02"]
    assert [e["digest"] for e in lock["entries"]] == [_sha(brief_b), _sha(notes_b)]

    # 4) 做法：recipe card 由 recipe/spec/graph 派生（example 已验证 → ready/runnable）
    from nf_app.canonical import digest as digest_value

    example = {"name": "standard", "input": {"SLT-01": "法师", "SLT-02": "塔"},
               "expected_output_digest": "e" * 64}
    example_path = _write(tmp_path / "example.json", example)
    results = [{"name": "standard", "input_digest": digest_value(example["input"]),
                "output_digest": "e" * 64, "ok": True,
                "run_ref": "nf://order/po_journey-0001@1/run/r1-01"}]
    results_path = _write(tmp_path / "example-results.json", results)
    card = _ok("recipe", "card", str(fx["recipe_path"]), "--root", str(root),
               "--spec", str(fx["spec_path"]), "--graph", str(fx["graph_path"]),
               "--example", str(example_path), "--example-results", str(results_path), "--now", AT)
    assert card["schema"] == "nf-recipe-card/1" and card["status"] == "ready"
    assert card["runnable"] is True and card["gaps"] == []
    assert card["recipe_ref"]["digest"] == fx["recipe_digest"]
    assert [i["slot"] for i in card["inputs"]] == ["SLT-01", "SLT-02"]
    assert card["steps"] and {s["id"] for s in card["steps"]} == {"N01", "N02"}

    # 5) release 后注入失败点：改坏输入 → 运行在写 run_dir 之前被输入指纹锁拒绝（零写）
    released = _ok("order", "release", oid, "--root", str(root), "--at", AT)
    assert released["order"]["state"] == "released"
    plan_path = _write(tmp_path / "plan.json", _journey_plan())
    texts = {"SLT-01": BRIEF_TEXT, "SLT-02": NOTES_TEXT}
    inputs_path = _write(tmp_path / "texts.json", texts)
    original_brief = (root / "brief.txt").read_bytes()
    (root / "brief.txt").write_bytes(original_brief + b"tampered after release\n")
    before_fail = _tree(root)
    fail = _err("order", "run", oid, "--root", str(root), "--plan", str(plan_path),
                "--spec", str(fx["spec_path"]), "--inputs", str(inputs_path), "--at", AT,
                code="NF-FPR-007")
    assert fail["exit"] != 0
    assert _tree(root) == before_fail, "输入指纹失败必须零写"
    assert not (root / "runs").exists(), "输入指纹失败不得创建 run_dir"
    (root / "brief.txt").write_bytes(original_brief)  # 修回输入，继续 happy

    # 6) 运行：真实 order run → assemble-run；run 引用回到 released 单
    run = _ok("order", "run", oid, "--root", str(root), "--plan", str(plan_path),
              "--spec", str(fx["spec_path"]), "--inputs", str(inputs_path), "--at", AT)
    run_dir = Path(run["run_dir"])
    assert run["run"]["status"] == "completed"
    order_doc = _load(root / "orders" / f"{oid}.json")
    assert order_doc["state"] == "released" and len(order_doc["runs"]) == 1
    assert order_doc["runs"][0]["run_id"] == run["run"]["run_id"]

    # 7) 产物：result.md 由真实 spec/inputs 渲染；meta/provenance/锁/run 状态齐备
    result_md = run_dir / "result.md"
    assert result_md.is_file()
    rendered = result_md.read_text(encoding="utf-8")
    assert "## 开场" in rendered and BRIEF_TEXT in rendered and NOTES_TEXT in rendered
    for name in ("result.meta.json", "provenance.json", "run.json", "input-lock.json", "lock.json"):
        assert (run_dir / name).is_file(), name
    assert _load(run_dir / "run.json")["status"] == "completed"
    assert _load(run_dir / "input-lock.json")["lock_digest"] == run["run_ref"]["input_lock_digest"]

    # 8) 交付打包：bundle export 生成 BagIt/RO-Crate 复现包，bundle verify 全过
    bundle_dir = tmp_path / "bundle"
    bundle = _ok("bundle", "export", oid, "--root", str(root), "--out", str(bundle_dir),
                 "--recipe", str(fx["recipe_path"]), "--spec", str(fx["spec_path"]),
                 "--inputs", str(inputs_path), "--source-date-epoch", "1766455200")
    assert Path(bundle["bundle_dir"]).is_dir() and bundle["bundle_id"].startswith("rb_")
    assert (bundle_dir / "bagit.txt").is_file()
    assert (bundle_dir / "data" / "outputs" / "result.md").is_file()
    assert bundle.get("missing") == []
    bverify = _ok("bundle", "verify", str(bundle_dir))
    assert bverify["ok"] is True and bverify["verdict"] == "pass" and bverify["state"] == "complete"
    assert bverify["missing"] == [] and bverify["divergences"] == []
    assert bverify["bag_valid"] and bverify["bundle_valid"] and bverify["crate_valid"]

    # 9) 交付回执：对真实打包目录逐文件 sha256/bytes → receipt；独立 verify + status
    delivered = _ok("delivery-receipt", "deliver", oid, "--root", str(root),
                    "--dir", str(bundle_dir), "--confirm", "--reason", "T-02 D2 journey1 交付",
                    "--by", "human:alice", "--at", AT2)
    assert delivered["action"] == "delivered" and delivered["seq"] == 1
    assert delivered["order_written"] is False and delivered["files_written"] is False
    receipt = delivered["receipt"]
    assert receipt["schema"] == "nf-delivery-receipt/1"
    assert receipt["order_id"] == oid and receipt["order_state_at_delivery"] == "released"
    assert receipt["delivered_by"]["id"] == "human:alice" and receipt["delivered_by"]["kind"] == "human"
    bundle_tree = _tree(bundle_dir)
    assert len(receipt["files"]) == len(bundle_tree) and len(bundle_tree) > 0
    for row in receipt["files"]:
        raw = (bundle_dir / row["path"]).read_bytes()
        assert row["digest"] == _sha(raw) and row["bytes"] == len(raw), row["path"]
    assert receipt["files_digest"] == digest_value(receipt["files"])
    receipt_path = root / "delivery-receipts" / oid / f"{receipt['id']}.json"
    assert receipt_path.is_file() and _load(receipt_path) == receipt
    verified = _ok("delivery-receipt", "verify", receipt["id"], "--root", str(root))
    assert verified["verified"] is True
    status = _ok("delivery-receipt", "status", oid, "--root", str(root))
    assert status["state"] == "up_to_date" and status["up_to_date"] is True


# --------------------------------------------------------------------------- journey 2


def test_journey2_goal_candidates_block_fix_recheck(core: Path, tmp_path: Path):
    """从目标倒推 → 候选 → 确认建单 → can-build 阻断提示 → 修交付单元 → 再预检通过。"""
    root = tmp_path / "root"
    root.mkdir()
    fx = _journey_assets(tmp_path, root)
    oid = "po_goal-0001"

    sample = "## 开场\n\n角色：一位把复杂工序讲明白的编辑。\n\n地点：一张可以逐项验收的交付表。\n"
    sample_path = tmp_path / "sample.md"
    sample_path.write_text(sample, encoding="utf-8")
    proposal_path = tmp_path / "proposal.json"
    candidates_path = _write(tmp_path / "candidates.json", [{
        "kind": "recipe", "id": "rcp-journey", "version": "1.0.0",
        "digest": fx["recipe_digest"], "form": "longform", "format": "md",
    }])

    # 1) 从目标倒推（只读分析；不写 order store）
    proposal = _ok("order", "from-goal", "--root", str(root), "--sample", str(sample_path),
                   "--spec", str(fx["spec_path"]), "--candidates", str(candidates_path),
                   "--form", "longform", "--format", "md", "--title", "目标倒推 E2E 单",
                   "--out", str(proposal_path))
    assert proposal["schema"] == "nf-order-proposal/1"
    assert proposal["requirements"] and all(r["evidence"] for r in proposal["requirements"])
    assert [i["slot"] for i in proposal["inputs_needed"]] == ["SLT-01", "SLT-02"]
    # 2) 候选路径来自 --candidates，带 digest/fit/missing/why，初始未选中
    cands = [c for c in proposal["candidate_paths"] if c["kind"] == "recipe"]
    assert len(cands) == 1
    assert cands[0]["id"] == "rcp-journey" and cands[0]["digest"] == fx["recipe_digest"]
    assert cands[0]["selected"] is False and cands[0]["fit"] == "high"
    assert cands[0]["why"] and cands[0]["missing"] == []
    assert not (root / "orders").exists(), "from-goal 必须只读不建单"

    # 未确认的提案不允许建单（NF-GOAL-005，零写）
    _err("order", "from-proposal", str(proposal_path), "--root", str(root), "--id", oid,
         "--form", "longform", "--at", AT, code="NF-GOAL-005")
    assert not (root / "orders").exists()

    # 3) 确认全部 + 选候选路径 → 建 draft 单（不自动 release/run）
    confirmed_path = tmp_path / "confirmed.json"
    confirmed = _ok("order", "proposal-edit", str(proposal_path), "--root", str(root),
                    "--confirm-all", "--select-path", "0", "--out", str(confirmed_path))
    assert confirmed["proposal_digest"] != proposal["proposal_digest"]
    assert any(c["id"] == "rcp-journey" and c["selected"] is True for c in confirmed["candidate_paths"])
    assert all(r["status"] in ("confirmed", "rejected") for r in confirmed["requirements"])
    built = _ok("order", "from-proposal", str(confirmed_path), "--root", str(root),
                "--id", oid, "--form", "longform", "--at", AT)
    order = built["order"]
    assert order["state"] == "draft" and order["runs"] == [] and order["release_digest"] is None
    assert order["recipe"]["id"] == "rcp-journey" and order["recipe"]["digest"] == fx["recipe_digest"]
    assert order["delivery_form"]["id"] == "longform"

    # 4) 输入：proposal 建单时 digest=null；绑定真实文件+digest 后 release
    brief_b, notes_b, inputs = _input_files(root)
    _ok("order", "edit", oid, "--root", str(root),
        "--from", str(_write(tmp_path / "inputs-patch.json", {"inputs": inputs})), "--at", AT)
    edited = _load(root / "orders" / f"{oid}.json")
    assert [i["digest"] for i in edited["inputs"]] == [_sha(brief_b), _sha(notes_b)]
    released = _ok("order", "release", oid, "--root", str(root), "--at", AT)
    assert released["order"]["state"] == "released"

    # 5) 预检：缺交付单元证据 → cannot_build（不是错误，exit 0），阻断带 kind/reason/fix
    plan_path = _write(tmp_path / "plan.json", _journey_plan())
    from nf_app.canonical import digest as digest_value

    inventory = {
        "schema": "nf-can-build-inventory/1",
        "source": "t02-journey2",
        "packs": [],
        "modules": [{"id": "mod-setting", "version": "1.0.0",
                     "provides": ["SLT-01", "SLT-02"], "cost": 1}],
        "assets": [],
        "gates": [],
        "recipes": [{"id": "rcp-journey", "version": "1.0.0", "digest": fx["recipe_digest"]}],
        "budget": 5,
    }
    inventory_path = _write(tmp_path / "inventory.json", inventory)
    before_cb = _tree(root)
    blocked = _ok("order", "can-build", oid, "--root", str(root), "--plan", str(plan_path),
                  "--inventory", str(inventory_path))
    assert _tree(root) == before_cb, "can-build 必须只读零写"
    assert blocked["schema"] == "nf-can-build/1" and blocked["verdict"] == "cannot_build"
    assert blocked["witness"] is None
    form_blockers = [b for b in blocked["blockers"] if b["kind"] == "delivery_form"]
    assert form_blockers and form_blockers[0]["reason_code"] == "delivery_form_missing"
    assert form_blockers[0]["message"] and form_blockers[0]["fix_options"]
    assert blocked["delivery_form"]["state"] == "missing"
    assert blocked["delivery_form"]["blocking"] is True
    assert blocked["delivery_form"].get("passed") is not True

    # 6) 修：按阻断提示补齐交付单元/格式 → 再预检 → can_build，可满足见证+全部 requirements met
    delivery_path = _write(tmp_path / "delivery.json",
                           {"units": ["title", "lead", "body", "sources"], "formats": ["md"]})
    fixed = _ok("order", "can-build", oid, "--root", str(root), "--plan", str(plan_path),
                "--inventory", str(inventory_path), "--delivery", str(delivery_path))
    assert _tree(root) == before_cb, "can-build 再预检仍必须零写"
    assert fixed["verdict"] == "can_build" and fixed["witness"] is not None
    assert fixed["delivery_form"]["passed"] is True and fixed["delivery_form"]["state"] == "passed"
    assert fixed["blockers"] == []
    assert all(r["status"] == "met" for r in fixed["requirements"])
    assert any(r["id"] == "req:delivery_form" and r["status"] == "met" for r in fixed["requirements"])
    assert len(fixed["can_build_digest"]) == 64
    assert fixed["can_build_digest"] != blocked["can_build_digest"]
    assert fixed["witness"]["fills"] == {"SLT-01": "mod-setting@1.0.0", "SLT-02": "mod-setting@1.0.0"}


# --------------------------------------------------------------------------- journey 3


def _dir_sha(directory: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(directory.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(directory).as_posix().encode("utf-8"))
            h.update(b"\0")
            h.update(p.read_bytes())
            h.update(b"\n")
    return h.hexdigest()


def test_journey3_legacy_iade_import_signed_receipt_mismatch_rollback(core: Path, tmp_path: Path):
    """导入旧 IADE → 本机 Ed25519 签名 receipt → 校验/失配提示 → 回滚到导入前基线。"""
    home = tmp_path / "home"
    home.mkdir()

    # 基线：现有 IADE 工作区里已有一篇当前文档；备份作为回滚点（备份放 home 之外）
    baseline_import = _core_ok(core, "iade-import-text", {
        "home": str(home), "name": "current.md", "text": "# Current\n\nbaseline body\n",
        "created_at": AT,
    })
    assert baseline_import["document"]["name"] == "current.md"
    baseline_tree = _tree(home)
    backup_path = tmp_path / "before-import.zip"
    backup = _core_ok(core, "iade-backup", {"home": str(home), "out_path": str(backup_path),
                                           "created_at": AT})
    assert backup_path.is_file() and backup["tree"] and backup["files"]
    assert _tree(home) == baseline_tree

    # 1) 导入旧 IADE：文件夹里的旧 markdown/txt → iade-import-folder
    old_inbox = tmp_path / "legacy_iade_inbox"
    old_inbox.mkdir()
    (old_inbox / "old-notes.md").write_text("# 旧 IADE 迁移笔记\n\n这是旧版 IADE 的正文。\n", encoding="utf-8")
    (old_inbox / "old-plan.txt").write_text("旧版 IADE 计划：先导出再校验。\n", encoding="utf-8")
    imported = _core_ok(core, "iade-import-folder", {
        "home": str(home), "dir": str(old_inbox), "created_at": AT2,
    })
    assert imported["imported"] == 2 and imported["skipped"] == 0
    listing = _core_ok(core, "iade-list", {"home": str(home)})
    names = sorted(d["name"] for d in listing["documents"])
    assert names == ["current.md", "old-notes.md", "old-plan.txt"]
    old_doc = next(d for d in listing["documents"] if d["name"] == "old-notes.md")
    opened = _core_ok(core, "iade-open", {"home": str(home), "document_id": old_doc["id"]})
    assert "旧版 IADE 的正文" in json.dumps(opened, ensure_ascii=False)

    # 2) 签名 receipt：subject=旧导入内容摘要；本机 Ed25519，自描述公钥/指纹
    subject = _dir_sha(old_inbox)
    created = _core_ok(core, "iade-receipt-create", {
        "home": str(home), "subject_digest": subject, "operation": "iade-import-legacy",
        "actor": "human:alice", "created_at": AT3,
    })
    receipt = created["receipt"]
    assert receipt["schema"] == "nf-iade-receipt/1" and receipt["id"].startswith("r_")
    assert receipt["subject_digest"] == subject and receipt["operation"] == "iade-import-legacy"
    assert receipt["actor"] == "human:alice" and receipt["created_at"] == AT3
    assert receipt["payload_digest"] == _sha(f"{subject}\niade-import-legacy\nhuman:alice".encode("utf-8"))
    assert len(receipt["signature"]) > 20 and receipt["public_key"] and len(receipt["key_fingerprint"]) == 64
    receipt_path = Path(created["path"])
    assert receipt_path.is_file() and _load(receipt_path) == receipt
    assert receipt_path.parent == home / "iade" / "receipts"

    # 3) 校验通过；钉住本机指纹也通过
    verified = _core_ok(core, "iade-receipt-verify", {"home": str(home), "receipt": receipt})
    assert verified["verified"] is True and verified["id"] == receipt["id"]
    pinned = _core_ok(core, "iade-receipt-verify", {
        "home": str(home), "receipt": receipt, "key_fingerprint": receipt["key_fingerprint"],
    })
    assert pinned["verified"] is True

    # 4) 失配提示：指纹钉错 / 回执被改 → NF-IADE-007 (exit 3)，校验只读零写
    snapshot_before_verify = _tree(home)
    bad_fp = _core_err(core, "iade-receipt-verify", {
        "home": str(home), "receipt": receipt, "key_fingerprint": "0" * 64,
    }, "NF-IADE-007")
    assert bad_fp["exit"] == 3 and "key_fingerprint" in bad_fp["error"]["message"]
    tampered = copy.deepcopy(receipt)
    tampered["actor"] = "human:mallory"
    bad = _core_err(core, "iade-receipt-verify", {"home": str(home), "receipt": tampered},
                    "NF-IADE-007")
    assert bad["exit"] == 3 and "payload_digest" in bad["error"]["message"]
    assert _tree(home) == snapshot_before_verify, "验签/失配必须零写"

    # 5) 回滚：缺 confirm → NF-IADE-001 零写；confirm=true → 精确回到导入前基线
    before_restore = _tree(home)
    no_confirm = _core_err(core, "iade-restore", {
        "home": str(home), "archive": str(backup_path),
    }, "NF-IADE-001")
    assert no_confirm["exit"] != 0
    assert _tree(home) == before_restore, "未确认回滚必须零写"
    restored = _core_ok(core, "iade-restore", {
        "home": str(home), "archive": str(backup_path), "confirm": True,
    })
    assert restored["restored"] is True and restored["tree"] == backup["tree"]
    assert restored["files"] == len(backup["files"])
    assert _tree(home) == baseline_tree, "回滚后 home/iade 必须与导入前逐字节一致"
    after = _core_ok(core, "iade-list", {"home": str(home)})
    assert [d["name"] for d in after["documents"]] == ["current.md"]
    assert not (home / "iade" / "receipts").exists(), "回滚后导入后新增的回执目录应被移除"
    assert not (home / "iade" / "keys").exists(), "回滚后导入后生成的本机密钥应被移除"
    # SR-05：回执自描述公钥，回滚/换钥后历史回执仍可独立验签
    verified_after = _core_ok(core, "iade-receipt-verify", {"home": str(home), "receipt": receipt})
    assert verified_after["verified"] is True and verified_after["id"] == receipt["id"]
