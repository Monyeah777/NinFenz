"""V7-01 生产模板（nf-production-template/1）e2e（14 道）。

覆盖 S1–S5：
1 schema 闭合/夹具/help/错误码；2 从跑通 released 单捕获 + 白名单脱敏；3 草稿/未跑/失败/归档拒绝零写；
4 recipe/goal/fixed_params/targets/gates/槽位规格捕获；5 版本递增+旧版本保留+冲突零写；
6 锁版不可静默改 + --new-version + 显式 unlock 留痕；7 tamper digest fail-closed；
8 instantiate 新 id/draft/继承/新 inputs 生效/原 order 生命周期；9 缺必填列 slot/path/fix 零写；
10 未知/多余/类型错/覆盖固定参数/默认值；11 旧 inputs/outputs/history sentinel 不入模板与新单；
12 CLI list/show/过滤/人读/旧版本；13 consent/错误码/零写/幂等；14 性能+文档 §63/§10+既有命令回归。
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

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import production_template as pt  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-01_PRODUCTION_TEMPLATE_TOP_BENCHMARK.md"
SCHEMA = SCHEMA_DIR / "production-template" / "nf-production-template.schema.json"
FX = REPO / "app" / "fixtures" / "production-template"

AT = "2026-12-18T19:30:00+08:00"
AT2 = "2026-12-18T19:35:00+08:00"
AT3 = "2026-12-18T19:40:00+08:00"
AT4 = "2026-12-18T19:45:00+08:00"
AT5 = "2026-12-18T19:50:00+08:00"
OLD_INPUT_SENTINEL = "OLD-INPUT-URI-SENTINEL-7f3a"
OLD_OUTPUT_SENTINEL = "OLD-OUTPUT-SENTINEL-91bc"
OLD_HISTORY_SENTINEL = "OLD-HISTORY-SENTINEL-55ad"
GOAL = "给孩子的温暖故事"
TID = "pt_test-0001"


def _cli(root: Path, *args: str):
    return run_cli("--json", "production-template", "--root", str(root), *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True, (env, res.stderr[:800])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, env
    e = env["error"]
    assert e.get("message") and e.get("fix"), e
    return env


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _ready_patch() -> dict:
    return {
        "intent": GOAL,
        "inputs": [
            {"slot": "brief", "uri": f"{OLD_INPUT_SENTINEL}.md", "digest": "a" * 64, "kind": "file"},
            {"slot": "notes", "uri": f"notes-{OLD_INPUT_SENTINEL}.md", "digest": "b" * 64, "kind": "text"},
        ],
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
        "parameters": {"audience": "kids", "tone": "warm", "rounds": 2},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}],
        "tags": [OLD_HISTORY_SENTINEL],
    }


def _make_source(root: Path, tmp_path: Path, oid: str = "po_src-0001", *, with_run: bool = True,
                 run_status: str = "completed", close: bool = False, patch: dict | None = None,
                 run_id: str = "0123456789abcdef") -> Path:
    patch = patch if patch is not None else _ready_patch()
    pp = _write_json(tmp_path / f"{oid}-patch.json", patch)
    env = run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", oid,
                  "--title", "源单标题", "--from", str(pp), "--at", AT)
    assert env.envelope()["ok"] is True, env.stderr
    rel = run_cli("--json", "order", "--root", str(root), "release", oid, "--at", AT)
    assert rel.envelope()["ok"] is True, rel.stderr
    if with_run:
        rdir = root / "runs" / oid / "r1-01"
        rdir.mkdir(parents=True, exist_ok=True)
        _write_json(rdir / "run.json", {
            "schema": "nf-run/1", "run_id": run_id, "status": run_status,
            "order_ref": {"order_id": oid, "revision": 1},
            "outputs": [OLD_OUTPUT_SENTINEL],
        })
        (rdir / "result.md").write_text(f"# output\n{OLD_OUTPUT_SENTINEL}\n", encoding="utf-8")
        rec = run_cli("--json", "order", "--root", str(root), "recover-runs", oid, "--at", AT2)
        assert rec.envelope()["ok"] is True, rec.stderr
        assert rec.envelope()["result"]["recovered"], rec.envelope()["result"]
    if close:
        cl = run_cli("--json", "order", "--root", str(root), "close", oid, "--reason", "交付验收通过", "--at", AT2)
        assert cl.envelope()["ok"] is True, cl.stderr
    return root / "orders" / f"{oid}.json"


def _saved(root: Path, tmp_path: Path, oid: str = "po_src-0001", tid: str = TID, name: str = "儿童故事长文模板",
           **src_kw) -> dict:
    if not (root / "orders" / f"{oid}.json").is_file():
        _make_source(root, tmp_path, oid, **src_kw)
    return pt.save_template(root, oid, name, by="human:alice", at=AT3, template_id=tid, confirm=True)


# 1. schema / fixtures / help / error codes
def test_q01_schema_closed_fixtures_help_and_error_codes():
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert schema["$schema"].endswith("2020-12/schema")
    assert schema["additionalProperties"] is False
    assert schema["properties"]["schema"] == {"const": "nf-production-template/1"}
    valid = json.loads((FX / "valid" / "nf-production-template.json").read_text(encoding="utf-8"))
    errs = list(jsonschema.Draft202012Validator(schema).iter_errors(valid))
    assert errs == [], [e.message for e in errs]
    assert pt.validate_template(valid) == []
    assert valid["template_digest"] == pt.template_digest(valid)
    invalids = sorted((FX / "invalid").glob("*.json"))
    assert len(invalids) >= 2
    for p in invalids:
        doc = json.loads(p.read_text(encoding="utf-8"))
        assert list(jsonschema.Draft202012Validator(schema).iter_errors(doc)), p.name
        assert pt.validate_template(doc), p.name
    codes = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in range(1, 16):
        assert f"NF-PTM-{i:03d}" in codes and codes[f"NF-PTM-{i:03d}"]["exit"] in (1, 2, 3, 4)
    proc = run_cli("--json", "production-template", "--help")
    assert proc.returncode == 0
    for verb in ("save", "update", "list", "show", "lock", "unlock", "instantiate"):
        assert verb in proc.stdout
    # 顶层 schema 计数不变（子目录存放，不影响既有 383 断言）
    assert not (SCHEMA_DIR / "nf-production-template.schema.json").exists()


# 2. capture from completed released order + whitelist redaction
def test_q02_capture_from_completed_released_order_and_redaction(tmp_path):
    root = tmp_path / "root"
    src_path = _make_source(root, tmp_path)
    src_bytes = src_path.read_bytes()
    res = _saved(root, tmp_path)
    t = res["template"]
    assert t["schema"] == "nf-production-template/1" and t["id"] == TID and t["version"] == 1 and t["status"] == "draft"
    assert t["source"]["order_id"] == "po_src-0001"
    assert t["source"]["state_at_capture"] == "released"
    order = json.loads(src_bytes.decode("utf-8"))
    assert t["source"]["order_digest"] == digest(order)
    assert t["created_by"] == "human:alice" and t["updated_by"] == "human:alice"
    assert t["template_digest"] == pt.template_digest(t)
    raw = Path(res["path"]).read_text(encoding="utf-8")
    for sentinel in (OLD_INPUT_SENTINEL, OLD_OUTPUT_SENTINEL, OLD_HISTORY_SENTINEL, "runs/po_src-0001", "r1-01"):
        assert sentinel not in raw, sentinel
    assert '"uri"' not in raw and '"runs":' not in raw and '"inputs":' not in raw
    # closed top-level keys, no raw inputs/outputs
    assert set(t.keys()) == set(pt.TOP_FIELDS)
    assert "inputs" not in t and "outputs" not in t and "runs" not in t
    # source order untouched
    assert src_path.read_bytes() == src_bytes
    # closed state source also eligible
    root2 = tmp_path / "root2"
    _make_source(root2, tmp_path, "po_src-closed1", close=True)
    r2 = pt.save_template(root2, "po_src-closed1", "已交付模板", template_id="pt_closed-0001", confirm=True)
    assert r2["template"]["source"]["state_at_capture"] == "closed"


# 3. capture rejects draft / no-run / failed / archived zero-write
def test_q03_capture_rejects_draft_failed_archived_and_no_run(tmp_path):
    root = tmp_path / "root"
    # draft order (no release/run)
    env = run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", "po_draft-0001",
                  "--title", "草稿", "--at", AT)
    assert env.envelope()["ok"] is True
    # released but no run
    _make_source(root, tmp_path, "po_norun-0001", with_run=False)
    # released + recorded run but status stopped (failed/gate)
    _make_source(root, tmp_path, "po_stopped-0001", run_status="stopped", run_id="1111111111111111")
    # archived draft
    env = run_cli("--json", "order", "--root", str(root), "new", "--legacy", "--id", "po_arch-0001",
                  "--title", "归档", "--at", AT)
    assert env.envelope()["ok"] is True
    env = run_cli("--json", "order", "--root", str(root), "archive", "po_arch-0001", "--at", AT)
    assert env.envelope()["ok"] is True
    before = _tree(root)
    for oid in ("po_draft-0001", "po_norun-0001", "po_stopped-0001", "po_arch-0001"):
        with pytest.raises(AppError) as ei:
            pt.save_template(root, oid, "不该生成", template_id="pt_bad-0001", confirm=True)
        assert ei.value.code == "NF-PTM-002" and ei.value.fix, (oid, ei.value)
    assert _tree(root) == before
    assert not (root / "production-templates").exists()
    # recorded run whose run.json order_ref drifted from current order -> reject
    root2 = tmp_path / "root2"
    _make_source(root2, tmp_path, "po_drift-0001")
    rj = root2 / "runs" / "po_drift-0001" / "r1-01" / "run.json"
    rs = json.loads(rj.read_text(encoding="utf-8"))
    rs["order_ref"]["revision"] = 99
    rj.write_text(json.dumps(rs), encoding="utf-8")
    before2 = _tree(root2)
    with pytest.raises(AppError) as ei:
        pt.save_template(root2, "po_drift-0001", "不该生成", template_id="pt_bad-0002", confirm=True)
    assert ei.value.code == "NF-PTM-002"
    assert _tree(root2) == before2
    # missing source order -> NF-PTM-003 zero write
    with pytest.raises(AppError) as ei:
        pt.save_template(root, "po_missing-0001", "不存在", template_id="pt_bad-0003", confirm=True)
    assert ei.value.code == "NF-PTM-003"
    assert _tree(root) == before


# 4. fixed recipe / goal / params / targets / gates captured; slots only name/kind/required/source_field
def test_q04_capture_keeps_recipe_goal_params_targets_gates_and_slot_specs(tmp_path):
    root = tmp_path / "root"
    _make_source(root, tmp_path, "po_fixed-0001")
    src = json.loads((root / "orders" / "po_fixed-0001.json").read_text(encoding="utf-8"))
    res = pt.save_template(root, "po_fixed-0001", "固定做法模板", template_id="pt_fixed-0001", confirm=True)
    t = res["template"]
    assert t["recipe"] == src["recipe"]
    assert t["goal"] == src["intent"] == GOAL
    assert t["fixed_params"] == src["parameters"] == {"audience": "kids", "tone": "warm", "rounds": 2}
    assert t["targets"] == src["targets"]
    assert t["gates"] == src["gates"]
    assert t["slots"] == [
        {"name": "brief", "required": True, "type": "file", "source_field": "inputs.brief"},
        {"name": "notes", "required": True, "type": "text", "source_field": "inputs.notes"},
    ]
    for s in t["slots"]:
        assert set(s.keys()) <= {"name", "label", "required", "type", "default", "source_field"}
        assert "uri" not in s and "digest" not in s and "value" not in s
    assert "s" * 64 not in json.dumps(t)


# 5. version update history & old versions preserved; conflict/invalid patch zero-write
def test_q05_update_creates_next_version_keeps_old_and_conflicts_zero_write(tmp_path):
    root = tmp_path / "root"
    _saved(root, tmp_path)
    v1 = root / "production-templates" / TID / "v1.json"
    v1_bytes = v1.read_bytes()
    upd = pt.update_template(root, TID, {"name": "新版模板", "goal": "新目标"}, by="human:bob", at=AT4,
                             expected_version=1, confirm=True)
    assert upd["action"] == "updated" and upd["version"] == 2 and upd["previous_version"] == 1
    assert upd["template"]["version"] == 2 and upd["template"]["previous_version"] == 1
    assert upd["template"]["name"] == "新版模板" and upd["template"]["goal"] == "新目标"
    assert upd["template"]["created_by"] == "human:alice" and upd["template"]["updated_by"] == "human:bob"
    assert len(upd["template"]["history"]) == 2
    assert upd["template"]["history"][-1]["action"] == "updated" and upd["template"]["history"][-1]["version"] == 2
    assert upd["template"]["template_digest"] != json.loads(v1_bytes)["template_digest"]
    assert v1.read_bytes() == v1_bytes  # old version immutable
    shown1 = pt.show_template(root, TID, 1)
    assert shown1["template"]["name"] == "儿童故事长文模板" and shown1["latest_version"] == 2
    assert [v["version"] for v in shown1["versions"]] == [1, 2]
    # second update via patch slots
    slots = copy.deepcopy(upd["template"]["slots"])
    slots[1]["required"] = False
    slots[1]["default"] = "默认备注"
    upd2 = pt.update_template(root, TID, {"slots": slots}, at=AT5, expected_version=2, confirm=True)
    assert upd2["version"] == 3 and len(upd2["template"]["history"]) == 3
    v2_bytes = (root / "production-templates" / TID / "v2.json").read_bytes()
    # conflict expected version -> NF-PTM-009, no v4
    with pytest.raises(AppError) as ei:
        pt.update_template(root, TID, {"name": "冲突"}, expected_version=2, confirm=True)
    assert ei.value.code == "NF-PTM-009"
    assert not (root / "production-templates" / TID / "v4.json").exists()
    # disallowed patch field -> NF-PTM-001, no write
    before = _tree(root)
    with pytest.raises(AppError) as ei:
        pt.update_template(root, TID, {"recipe": {"id": "x", "version": "1.0.0", "digest": "e" * 64}}, confirm=True)
    assert ei.value.code == "NF-PTM-001"
    assert _tree(root) == before
    assert (root / "production-templates" / TID / "v2.json").read_bytes() == v2_bytes
    # new template id conflict -> NF-PTM-009 (no overwrite of v1)
    with pytest.raises(AppError) as ei:
        pt.save_template(root, "po_src-0001", "重复 id", template_id=TID, confirm=True)
    assert ei.value.code == "NF-PTM-009"
    assert v1.read_bytes() == v1_bytes


# 6. lock immutability, --new-version, explicit unlock audit
def test_q06_lock_blocks_silent_edit_new_version_and_unlock_audit(tmp_path):
    root = tmp_path / "root"
    _saved(root, tmp_path)
    v1 = root / "production-templates" / TID / "v1.json"
    v1_bytes = v1.read_bytes()
    locked = pt.lock_template(root, TID, by="human:alice", reason="v1 已验收", at=AT4, expected_version=1, confirm=True)
    assert locked["action"] == "locked" and locked["template"]["status"] == "locked"
    assert locked["template"]["locked_by"] == "human:alice" and locked["template"]["locked_at"] == AT4
    assert v1.read_bytes() == v1_bytes  # lock does not rewrite version file
    lp = root / "production-templates" / TID / "locks" / "v1.json"
    assert lp.is_file()
    assert pt.show_template(root, TID)["template"]["status"] == "locked"
    again = pt.lock_template(root, TID, by="human:alice", reason="v1 已验收", confirm=True)
    assert again["action"] == "already"
    # silent edit refused, no v2
    with pytest.raises(AppError) as ei:
        pt.update_template(root, TID, {"name": "偷改"}, confirm=True)
    assert ei.value.code == "NF-PTM-007"
    assert not (root / "production-templates" / TID / "v2.json").exists()
    assert v1.read_bytes() == v1_bytes
    # locked version can still instantiate
    inst = pt.instantiate_template(root, TID, {"brief": "新简报", "notes": "新备注"}, order_id="po_lockuse-0001",
                                   confirm=True)
    assert inst["order"]["state"] == "draft" and inst["source_template"]["status"] == "locked"
    # --new-version creates v2 draft, keeps v1 locked
    newv = pt.update_template(root, TID, {"goal": "第二版目标"}, new_version=True, by="human:bob", at=AT5, confirm=True)
    assert newv["action"] == "versioned" and newv["version"] == 2 and newv["previous_version"] == 1
    assert newv["template"]["status"] == "draft" and newv["template"]["goal"] == "第二版目标"
    assert newv["template"]["history"][-1]["action"] == "versioned_from_locked"
    assert pt.show_template(root, TID, 1)["template"]["status"] == "locked"
    assert pt.show_template(root, TID)["template"]["version"] == 2
    # unlock audit on a fresh template
    root2 = tmp_path / "root2"
    _saved(root2, tmp_path, "po_src-0002", "pt_unlock-0001")
    lk = pt.lock_template(root2, "pt_unlock-0001", by="human:alice", reason="先锁", at=AT4, confirm=True)
    before_unlock = _tree(root2)
    with pytest.raises(AppError) as ei:
        pt.unlock_template(root2, "pt_unlock-0001", by="human:bob", reason="", confirm=True)
    assert ei.value.code == "NF-PTM-006" and _tree(root2) == before_unlock
    with pytest.raises(AppError) as ei:
        pt.unlock_template(root2, "pt_unlock-0001", by="", reason="x", confirm=True)
    assert ei.value.code == "NF-PTM-006" and _tree(root2) == before_unlock
    un = pt.unlock_template(root2, "pt_unlock-0001", by="human:bob", reason="需要修订", at=AT5, confirm=True)
    assert un["action"] == "unlocked" and un["template"]["status"] == "draft"
    assert un["unlock"]["original_lock_digest"] == lk["lock_digest"]
    assert un["unlock"]["reason"] == "需要修订" and un["unlock"]["unlocked_by"] == "human:bob"
    up = root2 / "production-templates" / "pt_unlock-0001" / "unlocks" / "v1.json"
    assert up.is_file()
    shown = pt.show_template(root2, "pt_unlock-0001")
    assert shown["template"]["status"] == "draft" and shown["unlock"]["reason"] == "需要修订"
    # relock same unlocked version refused
    with pytest.raises(AppError) as ei:
        pt.lock_template(root2, "pt_unlock-0001", by="human:alice", reason="再锁", confirm=True)
    assert ei.value.code == "NF-PTM-014"
    # update after unlock works -> v2
    u = pt.update_template(root2, "pt_unlock-0001", {"name": "解锁后修订"}, by="human:bob", confirm=True)
    assert u["version"] == 2 and u["template"]["status"] == "draft"
    # locking non-latest version refused
    with pytest.raises(AppError) as ei:
        pt.lock_template(root2, "pt_unlock-0001", version=1, by="human:alice", confirm=True)
    assert ei.value.code == "NF-PTM-014"


# 7. tamper digest fail-closed
def test_q07_tamper_digest_fail_closed(tmp_path):
    root = tmp_path / "root"
    _saved(root, tmp_path)
    v1 = root / "production-templates" / TID / "v1.json"
    doc = json.loads(v1.read_text(encoding="utf-8"))
    doc["name"] = "被篡改"
    v1.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    with pytest.raises(AppError) as ei:
        pt.show_template(root, TID)
    assert ei.value.code == "NF-PTM-008"
    listed = pt.list_templates(root)
    assert listed["templates"] == [] and listed["invalid"], listed
    assert any(i["error"]["code"] == "NF-PTM-008" for i in listed["invalid"])
    before = _tree(root)
    with pytest.raises(AppError) as ei:
        pt.instantiate_template(root, TID, {"brief": "x", "notes": "y"}, order_id="po_tamper-0001", confirm=True)
    assert ei.value.code == "NF-PTM-008"
    assert _tree(root) == before
    assert not (root / "orders" / "po_tamper-0001.json").exists()
    # tamper lock receipt on fresh root
    root2 = tmp_path / "root2"
    _saved(root2, tmp_path, "po_src-tamper2", "pt_tamper-0001")
    pt.lock_template(root2, "pt_tamper-0001", by="human:alice", reason="lock", confirm=True)
    lp = root2 / "production-templates" / "pt_tamper-0001" / "locks" / "v1.json"
    lk = json.loads(lp.read_text(encoding="utf-8"))
    lk["locked_by"] = "human:mallory"
    lp.write_text(json.dumps(lk, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    with pytest.raises(AppError) as ei:
        pt.show_template(root2, "pt_tamper-0001")
    assert ei.value.code == "NF-PTM-008"
    # unlock receipt tamper
    root3 = tmp_path / "root3"
    _saved(root3, tmp_path, "po_src-tamper3", "pt_tamper-0002")
    pt.lock_template(root3, "pt_tamper-0002", by="human:alice", reason="lock", confirm=True)
    pt.unlock_template(root3, "pt_tamper-0002", by="human:bob", reason="修订", confirm=True)
    up = root3 / "production-templates" / "pt_tamper-0002" / "unlocks" / "v1.json"
    u = json.loads(up.read_text(encoding="utf-8"))
    u["reason"] = "篡改理由"
    up.write_text(json.dumps(u, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    with pytest.raises(AppError) as ei:
        pt.show_template(root3, "pt_tamper-0002")
    assert ei.value.code == "NF-PTM-008"


# 8. instantiate new order inherits & passes original order lifecycle/digest
def test_q08_instantiate_new_order_inherits_and_validates(tmp_path):
    root = tmp_path / "root"
    _saved(root, tmp_path)
    src_before = (root / "orders" / "po_src-0001.json").read_bytes()
    pt.lock_template(root, TID, by="human:alice", reason="可复用", confirm=True)
    res = pt.instantiate_template(root, TID, {"brief": "新的输入文件.md", "notes": "全新的备注文本"},
                                  params={"extra_flag": True}, title="全新的故事单", order_id="po_new-0001",
                                  by="human:bob", at=AT5, confirm=True)
    o = res["order"]
    assert o["id"] == "po_new-0001" and o["state"] == "draft" and o["revision"] == 1
    assert o["schema"] == "nf-production-order/1" and o["title"] == "全新的故事单"
    t = pt.show_template(root, TID)["template"]
    assert o["recipe"] == t["recipe"]
    assert o["intent"] == GOAL
    assert o["parameters"] == {"audience": "kids", "tone": "warm", "rounds": 2, "extra_flag": True}
    assert o["targets"] == t["targets"] and o["gates"] == t["gates"]
    byslot = {i["slot"]: i for i in o["inputs"]}
    assert set(byslot) == {"brief", "notes"}
    assert byslot["brief"]["kind"] == "file" and byslot["brief"]["uri"] == "新的输入文件.md"
    assert byslot["brief"]["digest"] == hashlib.sha256("新的输入文件.md".encode("utf-8")).hexdigest()
    assert byslot["notes"]["kind"] == "text" and byslot["notes"]["uri"] is None
    assert byslot["notes"]["digest"] == hashlib.sha256("全新的备注文本".encode("utf-8")).hexdigest()
    assert all(i["digest"] and i["digest"] != "a" * 64 and i["digest"] != "b" * 64 for i in o["inputs"])
    assert res["canonical_digest"] == digest(o)
    assert res["source_template"]["id"] == TID and res["source_template"]["version"] == 1
    assert res["source_template"]["template_digest"] == t["template_digest"]
    assert res["source_template"]["status"] == "locked"
    tag = f"production-template:{TID}@v1:{t['template_digest']}"
    assert tag in o["tags"]
    assert t["template_digest"] in o["history"][0]["detail"] and TID in o["history"][0]["detail"]
    # stored canonical & original order-check accepts it
    stored = json.loads((root / "orders" / "po_new-0001.json").read_text(encoding="utf-8"))
    assert stored == o
    assert (root / "orders" / "po_new-0001.json").read_bytes() == pt.canonical_bytes(o)
    chk = run_cli("--json", "order", "--root", str(root), "check", "po_new-0001")
    assert chk.envelope()["ok"] is True and chk.envelope()["result"]["valid"] is True
    shown = run_cli("--json", "order", "--root", str(root), "show", "po_new-0001")
    assert shown.envelope()["ok"] is True and shown.envelope()["result"]["order"]["state"] == "draft"
    # 新单还能继续走原有 release 生命周期（不只是 schema 通过）
    rel = run_cli("--json", "order", "--root", str(root), "release", "po_new-0001", "--at", AT5)
    assert rel.envelope()["ok"] is True, rel.stderr
    assert rel.envelope()["result"]["order"]["state"] == "released"
    assert rel.envelope()["result"]["order"]["release_digest"] == rel.envelope()["result"]["frozen_digest"]
    # original order untouched; template unchanged
    assert (root / "orders" / "po_src-0001.json").read_bytes() == src_before
    assert pt.show_template(root, TID)["template"]["template_digest"] == t["template_digest"]
    # temp caller title default = template name
    res2 = pt.instantiate_template(root, TID, {"brief": "b2", "notes": "n2"}, order_id="po_new-0002", confirm=True)
    assert res2["order"]["title"] == t["name"]
    assert res2["order"]["inputs"][0]["digest"] != o["inputs"][0]["digest"]


# 9. missing required -> concrete slot/path/fix, zero write (CLI + module)
def test_q09_missing_required_lists_slot_path_fix_and_zero_write(tmp_path):
    root = tmp_path / "root"
    _saved(root, tmp_path)
    before = _tree(root)
    env = _err(_cli(root, "instantiate", "--id", TID, "--inputs", '{"brief": "只给一个"}', "--confirm"), "NF-PTM-010")
    assert env["exit"] == 1
    res = env["result"]
    assert res["missing"] == ["notes"] and res["order_written"] is False
    issue = next(i for i in res["issues"] if i["slot"] == "notes")
    assert issue["path"] == "$.inputs.notes" and issue["code"] == "NF-PTM-010"
    assert "notes" in issue["message"] and "notes" in issue["fix"] and "required" not in issue["fix"]
    assert _tree(root) == before
    assert not (root / "orders" / "po_").exists()
    assert not list((root / "orders").glob("*.lock"))
    # none given: both slots listed
    env2 = _err(_cli(root, "instantiate", "--id", TID, "--confirm"), "NF-PTM-010")
    assert set(env2["result"]["missing"]) == {"brief", "notes"}
    assert len(env2["result"]["issues"]) == 2
    assert _tree(root) == before
    # module error carries result too and writes nothing
    with pytest.raises(AppError) as ei:
        pt.instantiate_template(root, TID, {}, order_id="po_never-0001", confirm=True)
    assert ei.value.code == "NF-PTM-010" and len(ei.value.result["missing"]) == 2
    assert _tree(root) == before


# 10. unknown/extra, type errors, fixed param override, defaults
def test_q10_unknown_extra_type_errors_override_defaults_zero_write(tmp_path):
    root = tmp_path / "root"
    _saved(root, tmp_path)
    before = _tree(root)
    env = _err(_cli(root, "instantiate", "--id", TID, "--inputs",
                    '{"brief": "b", "notes": "n", "extra": "x"}', "--confirm"), "NF-PTM-011")
    assert env["result"]["unknown"] == ["extra"]
    assert env["result"]["issues"][0]["path"] == "$.inputs.extra"
    assert _tree(root) == before
    for bad in ("123", "true", "null", '""', '"   "', '["x"]'):
        env = _err(_cli(root, "instantiate", "--id", TID, "--inputs",
                        '{"brief": "b", "notes": ' + bad + '}', "--confirm"), "NF-PTM-012")
        iss = env["result"]["issues"][0]
        assert iss["slot"] == "notes" and iss["path"] == "$.inputs.notes"
        assert "notes" in iss["fix"]
        assert _tree(root) == before
    # override fixed param -> NF-PTM-013 zero write (CLI inline)
    env = _err(_cli(root, "instantiate", "--id", TID, "--inputs", '{"brief": "b", "notes": "n"}',
                    "--params", '{"tone": "cold"}', "--order-id", "po_over-0001", "--confirm"), "NF-PTM-013")
    assert env["result"]["issues"][0]["path"] == "$.params.tone"
    assert not (root / "orders" / "po_over-0001.json").exists()
    assert _tree(root) == before
    # bad params JSON / non-object
    proc = _cli(root, "instantiate", "--id", TID, "--inputs", '{"brief":"b","notes":"n"}', "--params", "{oops", "--confirm")
    assert proc.envelope()["ok"] is False and proc.envelope()["error"]["code"] == "NF-PTM-001"
    assert _tree(root) == before
    # defaults: make notes optional with default; instantiate with only brief
    slots = copy.deepcopy(pt.show_template(root, TID)["template"]["slots"])
    slots[1]["required"] = False
    slots[1]["default"] = "默认备注内容"
    pt.update_template(root, TID, {"slots": slots}, confirm=True)
    res = pt.instantiate_template(root, TID, {"brief": "新简报"}, order_id="po_default-0001", confirm=True)
    assert res["filled_slots"] == ["brief"] and res["defaulted_slots"] == ["notes"]
    notes = next(i for i in res["order"]["inputs"] if i["slot"] == "notes")
    assert notes["digest"] == hashlib.sha256("默认备注内容".encode("utf-8")).hexdigest()
    assert notes["uri"] is None and notes["kind"] == "text"


# 11. old sentinel content absent in template and new order
def test_q11_old_sentinels_absent_from_template_and_new_order(tmp_path):
    root = tmp_path / "root"
    _saved(root, tmp_path)
    pt.lock_template(root, TID, by="human:alice", confirm=True)
    res = pt.instantiate_template(root, TID, {"brief": "brand-new-brief", "notes": "brand-new-notes"},
                                  order_id="po_fresh-0001", confirm=True)
    new_raw = (root / "orders" / "po_fresh-0001.json").read_text(encoding="utf-8")
    tpl_raw = (root / "production-templates" / TID / "v1.json").read_text(encoding="utf-8")
    for sentinel in (OLD_INPUT_SENTINEL, OLD_OUTPUT_SENTINEL, OLD_HISTORY_SENTINEL, "runs/po_src-0001", "r1-01"):
        assert sentinel not in tpl_raw, sentinel
        assert sentinel not in new_raw, sentinel
    assert "brand-new-brief" not in tpl_raw
    assert '"runs":[]' in new_raw.replace(" ", "")
    assert "a" * 64 not in new_raw and "b" * 64 not in new_raw
    # old output file exists in source runs, not copied anywhere under new order scope
    assert (root / "runs" / "po_src-0001" / "r1-01" / "result.md").is_file()
    assert not (root / "runs" / "po_fresh-0001").exists()


# 12. CLI list/show/filter/human and old version view
def test_q12_cli_list_show_filter_human_and_versions(tmp_path):
    root = tmp_path / "root"
    _saved(root, tmp_path, "po_src-0001", "pt_alpha-0001", "儿童故事长文模板")
    _saved(root, tmp_path, "po_src-0002", "pt_beta-0002", "企业周报模板")
    out = _ok(_cli(root, "list"))
    assert out["total"] == 2 and out["invalid"] == []
    assert [r["id"] for r in out["templates"]] == ["pt_beta-0002", "pt_alpha-0001"]
    assert all(r["status"] == "draft" and r["version"] == 1 for r in out["templates"])
    assert out["list_digest"] == digest({"templates": out["templates"], "invalid": out["invalid"]})
    _ok(_cli(root, "lock", "--id", "pt_alpha-0001", "--by", "human:alice", "--reason", "验收", "--confirm"))
    locked = _ok(_cli(root, "list", "--status", "locked"))
    assert locked["total"] == 1 and locked["templates"][0]["id"] == "pt_alpha-0001"
    assert locked["templates"][0]["locked_by"] == "human:alice"
    byname = _ok(_cli(root, "list", "--name", "周报"))
    assert byname["total"] == 1 and byname["templates"][0]["id"] == "pt_beta-0002"
    # human list/show output (non-json)
    h = run_cli("production-template", "--root", str(root), "show", "--id", "pt_alpha-0001")
    assert h.returncode == 0 and "pt_alpha-0001 v1 · locked" in h.stdout and "slots:" in h.stdout
    hl = run_cli("production-template", "--root", str(root), "list")
    assert hl.returncode == 0 and "pt_alpha-0001" in hl.stdout and "pt_beta-0002" in hl.stdout
    # update beta -> v2, show old version via CLI
    _ok(_cli(root, "update", "--id", "pt_beta-0002", "--name", "企业周报模板 v2", "--confirm"))
    shown = _ok(_cli(root, "show", "--id", "pt_beta-0002"))
    assert shown["template"]["name"] == "企业周报模板 v2" and shown["version"] == 2 and shown["latest_version"] == 2
    assert [v["version"] for v in shown["versions"]] == [1, 2]
    old = _ok(_cli(root, "show", "--id", "pt_beta-0002", "--version", "1"))
    assert old["template"]["name"] == "企业周报模板" and old["version"] == 1
    assert old["template_digest"] == old["recomputed_digest"]
    # not found / bad version
    _err(_cli(root, "show", "--id", "pt_nope-0001"), "NF-PTM-004")
    _err(_cli(root, "show", "--id", "pt_beta-0002", "--version", "9"), "NF-PTM-004")


# 13. consent/error codes/zero-write/idempotent + existing order semantics untouched
def test_q13_consent_gates_error_codes_and_zero_write(tmp_path):
    root = tmp_path / "root"
    _make_source(root, tmp_path)
    before = _tree(root)
    # save without --confirm
    env = _err(_cli(root, "save", "--from-order", "po_src-0001", "--name", "未确认", "--id", TID), "NF-PTM-006")
    assert env["exit"] == 3 and _tree(root) == before
    # save ok via CLI
    saved = _ok(_cli(root, "save", "--from-order", "po_src-0001", "--name", "CLI 模板", "--id", TID,
                     "--by", "human:alice", "--at", AT3, "--confirm"))
    assert saved["template"]["id"] == TID and saved["version"] == 1
    stage = _tree(root)
    for args in (
        ("update", "--id", TID, "--name", "x"),
        ("lock", "--id", TID, "--by", "human:alice"),
        ("unlock", "--id", TID, "--by", "human:alice", "--reason", "x"),
        ("instantiate", "--id", TID, "--inputs", '{"brief":"b","notes":"n"}', "--order-id", "po_no-0001"),
    ):
        env = _err(_cli(root, *args), "NF-PTM-006")
        assert env["exit"] == 3, args
        assert _tree(root) == stage, args
    # lock needs --by
    _err(_cli(root, "lock", "--id", TID, "--confirm"), "NF-PTM-006")
    assert _tree(root) == stage
    # valid lock; unlock needs by + non-empty reason
    _ok(_cli(root, "lock", "--id", TID, "--by", "human:alice", "--reason", "就绪", "--confirm"))
    stage2 = _tree(root)
    _err(_cli(root, "unlock", "--id", TID, "--by", "human:alice", "--confirm"), "NF-PTM-006")
    _err(_cli(root, "unlock", "--id", TID, "--reason", "需要", "--confirm"), "NF-PTM-006")
    _err(_cli(root, "unlock", "--id", TID, "--by", "human:alice", "--reason", "  ", "--confirm"), "NF-PTM-006")
    assert _tree(root) == stage2
    # idempotent lock
    again = _ok(_cli(root, "lock", "--id", TID, "--by", "human:alice", "--reason", "就绪", "--confirm"))
    assert again["action"] == "already"
    assert _tree(root) == stage2
    # without conflict, update via CLI
    upd = _ok(_cli(root, "update", "--id", TID, "--new-version", "--goal", "CLI 改目标", "--if-match-version", "1", "--confirm"))
    assert upd["version"] == 2 and upd["template"]["status"] == "draft" and upd["previous_version"] == 1
    _err(_cli(root, "update", "--id", TID, "--goal", "冲突", "--if-match-version", "1", "--confirm"), "NF-PTM-009")
    # instantiate via CLI with inline inputs and params
    ins = _ok(_cli(root, "instantiate", "--id", TID, "--version", "1", "--inputs",
                   '{"brief":"file-ref.md","notes":"new notes"}', "--params", '{"new_param":7}',
                   "--order-id", "po_cli-0101", "--confirm"))
    assert ins["order"]["id"] == "po_cli-0101" and ins["order"]["state"] == "draft"
    assert ins["order"]["parameters"]["new_param"] == 7 and ins["order"]["parameters"]["tone"] == "warm"
    assert ins["source_template"]["version"] == 1
    chk = run_cli("--json", "order", "--root", str(root), "check", "po_cli-0101")
    assert chk.envelope()["ok"] is True and chk.envelope()["result"]["valid"] is True
    # existing order semantics: draft cannot be released until...? source order remains released with run
    so = run_cli("--json", "order", "--root", str(root), "show", "po_src-0001")
    assert so.envelope()["ok"] is True and so.envelope()["result"]["order"]["state"] == "released"
    # no lock leftovers anywhere
    assert not list(root.rglob("*.lock"))


# 14. performance + docs §63/§10 + existing CLI regression
def test_q14_perf_docs_and_existing_cli_regression(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    _saved(root, tmp_path)
    pt.lock_template(root, TID, by="human:alice", confirm=True)
    n = 40
    t0 = time.perf_counter()
    for i in range(n):
        r = pt.instantiate_template(root, TID, {"brief": f"b{i}", "notes": f"n{i}"},
                                    order_id=f"po_perf-{i:04d}", confirm=True)
        assert r["order"]["state"] == "draft"
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_01_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert len(list((root / "orders").glob("po_perf-*.json"))) == n
    t1 = time.perf_counter()
    listed = pt.list_templates(root)
    assert listed["total"] == 1 and listed["templates"][0]["status"] == "locked"
    perf_results.append(perf_gate.check_samples("v7_01_e2e.elapsed_t1.max", budget_ms=1000.0, metric="max", samples_ms=[(time.perf_counter() - t1) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    for _ in range(30):
        assert pt.show_template(root, TID)["template"]["status"] == "locked"
    perf_results.append(perf_gate.check_samples("v7_01_e2e.elapsed_t2.max", budget_ms=1000.0, metric="max", samples_ms=[(time.perf_counter() - t2) * 1000.0], environment=_perf_env))
    # docs
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 63." in cli_doc and "nf production-template" in cli_doc
    section = cli_doc.split("## 63.")[1].split("\n## ")[0]
    for token in ("save", "update", "list", "show", "lock", "unlock", "instantiate", "NF-PTM-", "纯 Python", "Rust op", "MCP"):
        assert token in section, token
    plan_doc = PLAN.read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "CLI.md" in plan_doc and ("未做" in plan_doc or "偏差" in plan_doc)
    # existing CLI regression (order + compat + docs unaffected)
    h = run_cli("--json", "order", "--help")
    assert h.returncode == 0 and "release" in h.stdout and "run" in h.stdout
    env = run_cli("--json", "compat", "--help")
    assert env.returncode == 0
    c = run_cli("--json", "order", "--root", str(root), "list")
    assert c.envelope()["ok"] is True and c.envelope()["result"]["total"] == n + 1
    perf_gate.enforce(perf_results)


def test_q15_template_capture_preserves_input_contracts_and_instantiate_keeps_them(tmp_path):
    root = tmp_path / "root"
    patch = _ready_patch()
    patch["inputs"][0]["contract"] = "nf.asset.text@1"
    _make_source(root, tmp_path, patch=patch)
    saved = pt.save_template(root, "po_src-0001", "带合同模板", by="human:alice", at=AT3, template_id="pt_contract-0001", confirm=True)
    slots = {s["name"]: s for s in saved["template"]["slots"]}
    assert slots["brief"]["contract"] == "nf.asset.text@1"
    assert "contract" not in slots["notes"]
    inst = pt.instantiate_template(root, "pt_contract-0001", {"brief": "新简报", "notes": "新备注"}, order_id="po_contract-0001", confirm=True)
    inp = {x["slot"]: x for x in inst["order"]["inputs"]}
    assert inp["brief"]["contract"] == "nf.asset.text@1"
    assert "contract" not in inp["notes"]
