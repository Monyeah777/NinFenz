"""V6-46 候选区与真源隔离（nf-candidate-batch/1）S1–S5 e2e（真 core + CLI + schema/fixtures + 三面 + Studio 静态；MCP 见 desktop 测试）。

覆盖 14 道：
1 schema/fixtures/registry/docs/error codes；2 target 必填/存在/坏 target（零写）；3 submit 只写候选区且 target 原字节不变 + 只读零写；
4 多候选/batch + 与当前目标的 before/after Myers diff + stale；5 来源 actor/model/provider/context_digest/input_refs/task_id 保真；
6 accept 需 confirm+reason（缺→NF-CAND-030/031 零写）及状态机/参数校验；7 无效输出或无效 task → accepted 被拒→rejected 零改 target（不能入稿）；
8 有效 accept → 写接受记录 + output.text 原子应用到 target（target 字节=after）+ 第二候选 stale；9 幂等（submit/accept 重放）+ 摘要复算；
10 reject 不进源 + revise 留历史/needs_revision；11 discard 整批丢弃 pending/needs_revision、accepted/rejected 保留、不改 target；
12 stale baseline 零写 + batch/item/acceptance tamper（NF-CAND-007/040）+ verify/list；13 CLI 流程 + CLI/core 同 digest + consent/权限矩阵；
14 性能 + Studio 静态/键盘/读屏/未跑声明 + 既有面回归。

运行：python -X utf8 -m pytest app/tests/test_v6_46_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures"
T_CARDS = "5e6d80bad15f47a9ec4a982d2e1e0d63f24a1d35cb93da8eebe4a114dccf0e14"
F_CARDS = "a8b0def1391df5e585f08128d863ccd5b2d7b0bbef75baed93db4e6a061a0718"
AT = "2026-12-18T02:00:00+08:00"
AT2 = "2026-12-18T02:05:00+08:00"
AT3 = "2026-12-18T02:10:00+08:00"
AT4 = "2026-12-18T02:15:00+08:00"
TARGET_REL = "drafts/article.md"
TARGET_TEXT = "# Title\n\nOld body line.\n"
OUT1 = {"text": "# Title\n\nNew body line.\n", "ref": "c1"}
OUT2 = {"text": "# Title\n\nAlternative body line.\n", "ref": "c2"}

READ_OPS = ["candidate-list", "candidate-show", "candidate-diff", "candidate-verify"]
WRITE_OPS = ["candidate-submit", "candidate-accept", "candidate-reject", "candidate-revise", "candidate-discard"]
CAND_SCHEMAS = ["nf-candidate-batch", "nf-candidate-item", "nf-candidate-acceptance", "nf-candidate-operation",
                "nf-candidate-show", "nf-candidate-list", "nf-candidate-diff", "nf-candidate-verify"]


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[e.message for e in errs][:5]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _cli_ok(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] == 0 and env["ok"] is True, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), env
    assert env["error"].get("code") and env["error"].get("message") and env["error"].get("fix"), env
    return env


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"), str(env.get("result"))[:300])
    return env["result"]


def _fail(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), (op, env)
    if code is not None:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _fresh(tmp_path: Path, name: str = "root", text: str = TARGET_TEXT, rel: str = TARGET_REL) -> Path:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    t = root / rel
    t.parent.mkdir(parents=True, exist_ok=True)
    t.write_bytes(text.encode("utf-8"))
    return root


def _context() -> dict:
    return {"goal": "polish draft for V6-46 e2e", "draft_rev": 3}


def _origin(**over) -> dict:
    ctx = _context()
    o = {
        "actor": "agent:pytest",
        "model": {"provider": "acme", "name": "model-a", "id": "v1", "note": "e2e"},
        "context_digest": _digest(ctx),
        "context": ctx,
        "input_refs": [{"kind": "source", "id": "src_1", "digest": "a" * 64}],
    }
    o.update(over)
    return o


def _submit(core: Path, root: Path, outputs=None, **over) -> dict:
    req = {"root": str(root), "target": TARGET_REL, "outputs": outputs if outputs is not None else [OUT1, OUT2],
           "labels": ["primary", "alt"], "origin": _origin(), "at": AT, "by": "pytest"}
    req.update(over)
    return _ok(core, "candidate-submit", req)


def _accept(core: Path, root: Path, cid: str, **over) -> dict:
    req = {"root": str(root), "candidate_id": cid, "confirm": True, "reason": "e2e accept", "by": "pytest", "at": AT2}
    req.update(over)
    return _ok(core, "candidate-accept", req)


def _task_draft() -> dict:
    return {
        "schema": "nf-slot-task/1", "title": "V6-46 候选槽位任务",
        "slot": {"form_id": "cards", "unit_id": "cards", "path": "units.cards", "template_id": "tmpl_cards_start"},
        "input_refs": [{"kind": "template", "id": "tmpl_cards_start", "digest": T_CARDS},
                       {"kind": "source", "id": "src_cost", "digest": "a" * 64}],
        "context_refs": [{"kind": "form", "id": "cards", "digest": F_CARDS}],
        "output_schema": {"type": "object", "additionalProperties": False, "required": ["text"],
                          "properties": {"text": {"type": "string", "minLength": 12, "maxLength": 80}}},
        "constraints": [{"id": "len_text", "kind": "length_max", "path": "$.text", "value": 80},
                        {"id": "cite_src", "kind": "must_cite", "path": "$.text", "refs": ["src_cost"]}],
        "acceptance": [{"id": "has_text", "kind": "schema_required", "path": "$", "fields": ["text"]},
                       {"id": "cites_known", "kind": "cites_known_refs", "path": "$.text"}],
    }


TASK_GOOD = {"text": "候选任务输出：成本降低 32% [src_cost]"}
TASK_BAD = {"text": "太短"}


def _make_task(core: Path, root: Path) -> dict:
    return _ok(core, "slot-task-create", {"root": str(root), "task": _task_draft(), "confirm": True, "reason": "e2e task", "by": "pytest", "at": AT})


# ---------------------------------------------------------------- q1

def test_q01_schema_fixtures_registry_docs_and_error_codes():
    stems = sorted(p.name[:-len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383, len(stems)
    for name in CAND_SCHEMAS:
        assert name in stems
        jsonschema.Draft202012Validator.check_schema(_schema(name))
        assert list((FIX / "schema" / "valid" / name).glob("*.json")), f"{name} 缺正样例"
        assert len(list((FIX / "schema" / "invalid" / name).glob("*.json"))) >= 2, f"{name} 反样例少于 2"
    exp = _load(FIX / "schema" / "invalid" / "EXPECTED.json")["fixtures"]
    codes = {c["code"] for c in _load(SCHEMA_DIR / "error_codes.json")["codes"]}
    for k, v in exp.items():
        if v["schema"] in CAND_SCHEMAS:
            assert all(c in codes for c in v["codes"]), (k, v["codes"])
    for c in _load(SCHEMA_DIR / "error_codes.json")["codes"]:
        if c["code"].startswith("NF-CAND-"):
            assert c["message"] and c["fix"] and c["exit"] in (1, 2, 3), c
    for i in list(range(1, 11)) + [20, 21, 22, 30, 31, 32, 33, 40]:
        assert f"NF-CAND-{i:03d}" in codes, f"NF-CAND-{i:03d} 未登记"
    # 生成物新鲜度
    p = subprocess.run(["python", "-X", "utf8", str(REPO / "scripts" / "nf_tools.py"), "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert p.returncode == 0, p.stdout + p.stderr
    p = subprocess.run(["python", "-X", "utf8", str(REPO / "scripts" / "nf_capabilities.py"), "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert p.returncode == 0, p.stdout + p.stderr
    p = subprocess.run(["python", "-X", "utf8", str(REPO / "app" / "cli" / "tools" / "gen_fixtures.py"), "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert p.returncode == 0, p.stdout + p.stderr
    reg = _load(REPO / "app" / "capability-registry.json")
    by = {e["name"]: e for e in reg["entries"]}
    assert len(reg["entries"]) == 879
    for op in READ_OPS:
        e = by[op]
        assert e["annotations"]["readOnlyHint"] is True and e["annotations"]["idempotentHint"] is True, op
        assert e["consent_required"] is False and e["capability"] is None and e["side_effect"] == "none", op
    for op in WRITE_OPS:
        e = by[op]
        assert e["annotations"]["readOnlyHint"] is False and e["consent_required"] is True, op
        assert e["capability"] == "edit" and e["side_effect"] == "fs_write", op
        assert e["examples"] and any(x.get("output") for x in e["examples"]), f"{op} 缺实跑 golden"
    caps = _load(REPO / "protocol" / "capabilities.json")["capabilities"]
    for op in WRITE_OPS:
        assert caps.get(op) == "edit"
    tools = {o["name"]: o for o in _load(REPO / "app" / "nf-tools.json")["ops"]}
    for op in READ_OPS + WRITE_OPS:
        assert op in tools
    assert tools["candidate-submit"]["side_effect"] == "fs_write" and tools["candidate-diff"]["side_effect"] == "none"
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    for op in READ_OPS + WRITE_OPS:
        assert ("`" + op + "`") in cli_doc, op
    assert "## 42. `nf candidate` 子命令（V6-46 候选区与真源隔离" in cli_doc
    assert "nf-candidate-batch/1" in (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "5.56 V6-46 候选区与真源隔离" in (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- q2

def test_q02_target_required_exists_and_bad_target_zero_write(core, tmp_path):
    root = _fresh(tmp_path)
    before = _tree(root)
    # 缺 target / 空 outputs / 缺 origin / labels 长度不符
    bad_reqs = [
        {"root": str(root), "outputs": [OUT1], "origin": _origin(), "at": AT},
        {"root": str(root), "target": TARGET_REL, "outputs": [], "origin": _origin(), "at": AT},
        {"root": str(root), "target": TARGET_REL, "outputs": [OUT1], "at": AT},
        {"root": str(root), "target": TARGET_REL, "outputs": [OUT1, OUT2], "labels": ["one"], "origin": _origin(), "at": AT},
        {"root": str(root), "target": TARGET_REL, "outputs": [OUT1], "origin": {**_origin(), "actor": "  "}, "at": AT},
    ]
    for req in bad_reqs:
        _fail(core, "candidate-submit", req, "NF-CAND-001")
    # origin 上下文不一致 / 未知 origin 字段 / model 未知字段 / provider 不一致
    o = _origin(); o["context"] = {"other": 1}
    _fail(core, "candidate-submit", {"root": str(root), "target": TARGET_REL, "outputs": [OUT1], "origin": o, "at": AT}, "NF-CAND-001")
    o = _origin(); o["secret"] = "x"
    _fail(core, "candidate-submit", {"root": str(root), "target": TARGET_REL, "outputs": [OUT1], "origin": o, "at": AT}, "NF-CAND-001")
    o = _origin(); o["provider"] = "other-co"
    _fail(core, "candidate-submit", {"root": str(root), "target": TARGET_REL, "outputs": [OUT1], "origin": o, "at": AT}, "NF-CAND-001")
    o = _origin(); o["model"] = {"brand": "x"}
    _fail(core, "candidate-submit", {"root": str(root), "target": TARGET_REL, "outputs": [OUT1], "origin": o, "at": AT}, "NF-CAND-001")
    # target 不存在 / 目录 / 绝对路径 / .. / 候选区 / 非 UTF-8 / 过大
    _fail(core, "candidate-submit", {"root": str(root), "target": "drafts/nope.md", "outputs": [OUT1], "origin": _origin(), "at": AT}, "NF-CAND-002")
    (root / "drafts" / "adir").mkdir()
    _fail(core, "candidate-submit", {"root": str(root), "target": "drafts/adir", "outputs": [OUT1], "origin": _origin(), "at": AT}, "NF-CAND-002")
    for bad in (str(root / TARGET_REL).replace("\\", "/"), "../escape.md", "drafts/../../escape.md", "candidates/batches/x.json"):
        _fail(core, "candidate-submit", {"root": str(root), "target": bad, "outputs": [OUT1], "origin": _origin(), "at": AT}, "NF-CAND-003")
    (root / "drafts" / "binary.bin").write_bytes(b"\xff\xfe\x00\x01")
    _fail(core, "candidate-submit", {"root": str(root), "target": "drafts/binary.bin", "outputs": [OUT1], "origin": _origin(), "at": AT}, "NF-CAND-003")
    (root / "drafts" / "big.txt").write_bytes(b"x" * (262144 + 1))
    _fail(core, "candidate-submit", {"root": str(root), "target": "drafts/big.txt", "outputs": [OUT1], "origin": _origin(), "at": AT}, "NF-CAND-003")
    # 全部拒绝后候选区不存在、target 原字节未变
    assert not (root / "candidates").exists()
    for rel in ("drafts/adir", "drafts/binary.bin", "drafts/big.txt"):
        p = root / rel
        if p.is_dir(): p.rmdir()
        else: p.unlink()
    assert _tree(root) == before
    # 只读查询不存在对象 → 006/005
    _fail(core, "candidate-show", {"root": str(root), "candidate_id": "cd_" + "0" * 16}, "NF-CAND-006")
    _fail(core, "candidate-show", {"root": str(root), "batch_id": "cb_" + "0" * 16}, "NF-CAND-005")
    _fail(core, "candidate-accept", {"root": str(root), "candidate_id": "bad", "confirm": True, "reason": "x"}, "NF-CAND-001")
    _fail(core, "candidate-accept", {"root": str(root), "candidate_id": "cd_" + "0" * 16, "confirm": True, "reason": "x", "at": AT}, "NF-CAND-006")


# ---------------------------------------------------------------- q3

def test_q03_submit_writes_only_candidate_area_target_bytes_unchanged(core, tmp_path):
    root = _fresh(tmp_path)
    tgt = root / TARGET_REL
    orig_bytes = tgt.read_bytes()
    before = _tree(root)
    res = _submit(core, root)
    _js("nf-candidate-operation", res)
    assert res["action"] == "submit" and res["ok"] is True and res["already"] is False and res["changed"] is True
    bid = res["batch_id"]
    assert bid == "cb_" + bid[3:] and len(bid) == 19
    cids = res["candidate_ids"]
    assert len(cids) == 2 and len(set(cids)) == 2
    after = _tree(root)
    new_files = sorted(set(after) - set(before))
    assert new_files == [f"candidates/batches/{bid}.json"], new_files
    assert after[TARGET_REL] == before[TARGET_REL], "submit 改了 target！"
    assert tgt.read_bytes() == orig_bytes
    assert not (root / "candidates" / "acceptances").exists()
    batch = _load(root / "candidates" / "batches" / f"{bid}.json")
    _js("nf-candidate-batch", batch)
    for it in batch["items"]:
        _js("nf-candidate-item", it)
        assert it["status"] == "pending" and it["revision"] == 1 and it["history"] == []
        assert it["validation"]["valid"] is True and it["acceptance_id"] is None and it["applied_digest"] is None
        assert it["item_digest"] == _digest({k: v for k, v in it.items() if k != "item_digest"})
    assert batch["batch_digest"] == _digest({k: v for k, v in batch.items() if k != "batch_digest"})
    assert batch["target"]["baseline_digest"] == _sha_bytes(orig_bytes)
    assert batch["target"]["baseline_text"] == TARGET_TEXT
    assert batch["target"]["baseline_bytes"] == len(orig_bytes)
    assert batch["status"] == "open" and batch["task_id"] is None and batch["task_digest"] is None
    # 只读 ops 不改盘
    t0 = _tree(root)
    _ok(core, "candidate-list", {"root": str(root)})
    _ok(core, "candidate-show", {"root": str(root), "candidate_id": cids[0]})
    _ok(core, "candidate-show", {"root": str(root), "batch_id": bid})
    _ok(core, "candidate-diff", {"root": str(root), "candidate_id": cids[0]})
    _ok(core, "candidate-verify", {"root": str(root)})
    assert _tree(root) == t0
    # 空 root 只读 list 不创建目录
    empty = tmp_path / "empty-root"; empty.mkdir()
    lst0 = _ok(core, "candidate-list", {"root": str(empty)})
    assert lst0["count"] == 0 and lst0["batches"] == [] and lst0["invalid"] == []
    assert list(empty.iterdir()) == []


# ---------------------------------------------------------------- q4

def test_q04_multi_candidate_batch_and_diff_vs_target(core, tmp_path):
    root = _fresh(tmp_path)
    outs = [OUT1, OUT2, {"text": "# Title\n\nOld body line.\n"}]
    res = _submit(core, root, outputs=outs, labels=["primary", "alt", "same"])
    bid = res["batch_id"]; cids = res["candidate_ids"]
    batch = res["batch"]
    assert len(batch["items"]) == 3 and len(cids) == 3
    assert [it["label"] for it in batch["items"]] == ["primary", "alt", "same"]
    assert (root / TARGET_REL).read_text(encoding="utf-8") == TARGET_TEXT
    d = _ok(core, "candidate-diff", {"root": str(root), "candidate_id": cids[0]})
    _js("nf-candidate-diff", d)
    assert d["before"] == TARGET_TEXT and d["after"] == outs[0]["text"]
    assert d["diff"]["before_digest"] == _sha_bytes(TARGET_TEXT.encode("utf-8")) == d["baseline_digest"]
    assert d["diff"]["after_digest"] == _sha_bytes(outs[0]["text"].encode("utf-8")) == d["after_digest"] == batch["items"][0]["after_digest"]
    assert d["current_target_digest"] == d["baseline_digest"] and d["stale"] is False and d["changed"] is True
    df = d["diff"]
    assert df["algorithm"] == "myers" and df["changed"] is True and df["exact"] in (True, False)
    assert df["stats"] == {"added": 1, "removed": 1, "equal": 2}
    lines = [(ln["op"], ln["text"]) for h in df["hunks"] for ln in h["lines"]]
    assert ("-", "Old body line.") in lines and ("+", "New body line.") in lines
    assert d["diff"] == batch["items"][0]["diff"], "候选保存的 diff 与候选对照返回一致"
    assert d["diff_digest"] == _digest({k: v for k, v in d.items() if k != "diff_digest"})
    assert d["status"] == "pending" and d["revision"] == 1
    # 多候选各有 diff
    d2 = _ok(core, "candidate-diff", {"root": str(root), "candidate_id": cids[1]})
    assert d2["after"] == outs[1]["text"] and d2["diff"]["hunks"] and d2["after_digest"] != d["after_digest"]
    # 与当前目标相同的候选 → changed=false、hunks=[]、added=removed=0
    d3 = _ok(core, "candidate-diff", {"root": str(root), "candidate_id": cids[2]})
    assert d3["changed"] is False and d3["diff"]["changed"] is False and d3["diff"]["hunks"] == []
    assert d3["diff"]["stats"] == {"added": 0, "removed": 0, "equal": 3}
    assert d3["after"] == d3["before"]
    # 目标仍未被任何 submit/diff 改动
    assert (root / TARGET_REL).read_text(encoding="utf-8") == TARGET_TEXT
    lst = _ok(core, "candidate-list", {"root": str(root)})
    assert lst["count"] == 3 and len(lst["batches"]) == 1 and lst["invalid"] == []
    assert lst["batches"][0]["counts"] == {"pending": 3, "accepted": 0, "rejected": 0, "needs_revision": 0, "discarded": 0, "needs_evidence": 0}
    assert lst["list_digest"] == _digest({k: v for k, v in lst.items() if k != "list_digest"})


# ---------------------------------------------------------------- q5

def test_q05_provenance_model_context_and_task_binding(core, tmp_path):
    root = _fresh(tmp_path)
    res = _submit(core, root)
    batch = res["batch"]; bid = res["batch_id"]
    o = batch["origin"]
    assert o["actor"] == "agent:pytest"
    assert o["model"] == {"provider": "acme", "name": "model-a", "id": "v1", "note": "e2e"}
    assert o["provider"] == "acme"
    assert o["context_digest"] == _digest(_context())
    assert o["context"] == _context()
    assert o["input_refs"] == [{"kind": "source", "id": "src_1", "digest": "a" * 64}]
    show = _ok(core, "candidate-show", {"root": str(root), "candidate_id": res["candidate_ids"][0]})
    assert show["valid"] is True and show["kind"] == "candidate"
    assert show["show_digest"] == _digest({k: v for k, v in show.items() if k != "show_digest"})
    lst = _ok(core, "candidate-list", {"root": str(root)})
    assert lst["candidates"][0]["actor"] == "agent:pytest" and lst["candidates"][0]["model_name"] == "model-a" and lst["candidates"][0]["provider"] == "acme"
    # 换模型（同 target/baseline/outputs/context）→ 不同 batch_id/origin_digest，各自留痕
    o2 = _origin(); o2["model"] = {"provider": "other-co", "name": "model-b"}
    res2 = _submit(core, root, outputs=[OUT1], labels=["primary"], origin=o2)
    assert res2["batch_id"] != bid and res2["already"] is False
    assert res2["batch"]["origin"]["model"]["name"] == "model-b" and res2["batch"]["origin"]["provider"] == "other-co"
    # 换 context → 不同 batch_id
    o3 = _origin(); o3["context"] = {"goal": "different"}; o3["context_digest"] = _digest(o3["context"])
    res3 = _submit(core, root, outputs=[OUT1], labels=["primary"], origin=o3)
    assert res3["batch_id"] not in (bid, res2["batch_id"])
    # 无 context 快照、仅摘要 + 无 model 也合法（摘要仍保留）
    o4 = {"actor": "human:alice", "context_digest": "b" * 64}
    res4 = _submit(core, root, outputs=[OUT1], labels=["primary"], origin=o4)
    assert res4["batch"]["origin"]["model"] is None and res4["batch"]["origin"]["provider"] is None
    assert res4["batch"]["origin"]["context_digest"] == "b" * 64 and res4["batch"]["origin"]["context"] is None
    # 绑定 V6-45 槽位任务：good → validation valid + task_checked + task_digest 绑定
    task = _make_task(core, root)
    tid = task["task_id"]
    rtask = _submit(core, root, outputs=[TASK_GOOD], labels=["task-good"], origin=_origin(), task_id=tid)
    it = rtask["batch"]["items"][0]
    assert rtask["batch"]["task_id"] == tid and rtask["batch"]["task_digest"] == task["task_digest"]
    assert it["validation"]["task_checked"] is True and it["validation"]["valid"] is True
    assert it["validation"]["task_id"] == tid and it["validation"]["task_digest"] == task["task_digest"]
    assert it["validation"]["checks"] and all(c["verdict"] == "pass" for c in it["validation"]["checks"])
    # 不合 task 约束的输出：可以落候选区（pending）但 validation.valid=false，issues 带 task 规则
    rbad = _submit(core, root, outputs=[TASK_BAD], labels=["task-bad"], origin=_origin(), task_id=tid)
    ib = rbad["batch"]["items"][0]
    assert ib["status"] == "pending" and ib["validation"]["valid"] is False and ib["validation"]["task_checked"] is True
    codes = [i["code"] for i in ib["validation"]["issues"]]
    assert "NF-CAND-021" in codes and any(c.startswith("NF-STASK-02") for c in codes), codes
    # 未知 task_id → submit 直接拒（NF-CAND-022 exit 3 零写）
    before = _tree(root)
    _fail(core, "candidate-submit", {"root": str(root), "target": TARGET_REL, "outputs": [TASK_GOOD], "origin": _origin(), "task_id": "st_" + "0" * 16, "at": AT}, "NF-CAND-022")
    assert _tree(root) == before, "task 不可用的 submit 必须零写"


# ---------------------------------------------------------------- q6

def test_q06_accept_gates_confirm_reason_and_validation_zero_write(core, tmp_path):
    root = _fresh(tmp_path)
    res = _submit(core, root)
    cid = res["candidate_ids"][0]
    before = _tree(root)
    env = _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "reason": "x", "at": AT2}, "NF-CAND-030")
    assert env["exit"] == 3
    env = _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "confirm": False, "reason": "x", "at": AT2}, "NF-CAND-030")
    assert env["exit"] == 3
    env = _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "confirm": True, "reason": "", "at": AT2}, "NF-CAND-031")
    assert env["exit"] == 3
    env = _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "confirm": True, "reason": "   ", "at": AT2}, "NF-CAND-031")
    assert env["exit"] == 3
    # reject / revise / discard 缺 reason → 031 零写
    _fail(core, "candidate-reject", {"root": str(root), "candidate_id": cid, "reason": "", "at": AT2}, "NF-CAND-031")
    _fail(core, "candidate-revise", {"root": str(root), "candidate_id": cid, "output": OUT2, "reason": " ", "at": AT2}, "NF-CAND-031")
    _fail(core, "candidate-discard", {"root": str(root), "batch_id": res["batch_id"], "reason": "", "at": AT2}, "NF-CAND-031")
    # 缺 / 坏参数
    _fail(core, "candidate-accept", {"root": str(root), "confirm": True, "reason": "x"}, "NF-CAND-001")
    _fail(core, "candidate-accept", {"root": str(root), "candidate_id": "cd_short", "confirm": True, "reason": "x"}, "NF-CAND-001")
    _fail(core, "candidate-revise", {"root": str(root), "candidate_id": cid, "output": OUT2}, "NF-CAND-031")
    _fail(core, "candidate-discard", {"root": str(root), "batch_id": "nope", "reason": "x"}, "NF-CAND-001")
    assert _tree(root) == before, "拒绝的 accept/reject/revise/discard 必须零写"
    show = _ok(core, "candidate-show", {"root": str(root), "candidate_id": cid})
    assert show["candidate"]["status"] == "pending" and show["acceptance"] is None
    assert (root / TARGET_REL).read_text(encoding="utf-8") == TARGET_TEXT
    # 非请求类型
    env = _call(core, "candidate-accept", [])
    assert env["exit"] != 0 and env["error"]["code"] in ("NF-E-003", "NF-CAND-001")


# ---------------------------------------------------------------- q7

def test_q07_invalid_output_or_task_accept_rejected_cannot_enter_manuscript(core, tmp_path):
    root = _fresh(tmp_path)
    # 候选 1：无 text 的 output
    res = _submit(core, root, outputs=[{"note": "no text"}, {"text": ""}, {"text": 123}, OUT1], labels=["a", "b", "c", "d"])
    bid = res["batch_id"]; cids = res["candidate_ids"]
    items = res["batch"]["items"]
    for i in (0, 1, 2):
        assert items[i]["status"] == "pending" and items[i]["validation"]["valid"] is False
        assert items[i]["diff"] is None and items[i]["after_digest"] is None
        assert items[i]["validation"]["issues"][0]["code"] == "NF-CAND-021"
    assert items[3]["validation"]["valid"] is True
    before_accept = _tree(root)
    target_bytes = (root / TARGET_REL).read_bytes()
    # accept 无效 → exit 1 + 结果 rejected；只改候选区；target 不变；无接受记录
    for i, code in ((0, "NF-CAND-021"), (1, "NF-CAND-021"), (2, "NF-CAND-021")):
        env = _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cids[i], "confirm": True, "reason": "try invalid", "at": AT2}, code)
        assert env["exit"] == 1
        r = env["result"]
        _js("nf-candidate-operation", r)
        assert r["ok"] is False and r["applied"] is False and r["status"] == "rejected" and r["action"] == "accept"
        assert r["candidate"]["status"] == "rejected" and r["candidate"]["validation"]["valid"] is False
        assert r["issues"] and r["issues"][0]["code"] == "NF-CAND-021" and r["issues"][0]["fix"]
        assert env["error"]["code"] == "NF-CAND-021" and env["error"]["fix"]
    assert (root / TARGET_REL).read_bytes() == target_bytes, "无效 accept 改了 target！"
    assert not (root / "candidates" / "acceptances").exists(), "无效 accept 不得产生接受记录"
    # rejected 候选不能 accept（NF-CAND-009），reject 重放幂等
    _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cids[0], "confirm": True, "reason": "x", "at": AT3}, "NF-CAND-009")
    rej = _ok(core, "candidate-reject", {"root": str(root), "candidate_id": cids[0], "reason": "already rejected", "at": AT3})
    assert rej["already"] is True and rej["changed"] is False and rej["status"] == "rejected"
    # 候选 d 仍有效但 target 未变：可接受
    acc = _accept(core, root, cids[3])
    assert acc["applied"] is True and (root / TARGET_REL).read_text(encoding="utf-8") == OUT1["text"]
    # 任务绑定：无效输出 accept → rejected（NF-CAND-021 + task issue），target 不变
    root2 = _fresh(tmp_path, "root2")
    task = _make_task(core, root2)
    rb = _submit(core, root2, outputs=[TASK_BAD], labels=["task-bad"], origin=_origin(), task_id=task["task_id"])
    bad_cid = rb["candidate_ids"][0]
    env = _fail(core, "candidate-accept", {"root": str(root2), "candidate_id": bad_cid, "confirm": True, "reason": "try bad task output", "at": AT2}, "NF-CAND-021")
    assert env["exit"] == 1 and env["result"]["status"] == "rejected"
    codes = [i["code"] for i in env["result"]["issues"]]
    assert "NF-CAND-021" in codes and any(c.startswith("NF-STASK-02") for c in codes), codes
    assert (root2 / TARGET_REL).read_text(encoding="utf-8") == TARGET_TEXT
    assert not (root2 / "candidates" / "acceptances").exists()
    # 任务被改/坏：已提交的有效候选 accept → rejected NF-CAND-022（task 不可用不能入稿）
    rg = _submit(core, root2, outputs=[TASK_GOOD], labels=["task-good"], origin=_origin(), task_id=task["task_id"])
    gcid = rg["candidate_ids"][0]
    tp = root2 / "slot-tasks" / f"{task['task_id']}.json"
    tam = _load(tp); tam["title"] = "tampered"; _write(tp, tam)
    env = _fail(core, "candidate-accept", {"root": str(root2), "candidate_id": gcid, "confirm": True, "reason": "task now broken", "at": AT2}, "NF-CAND-022")
    assert env["exit"] == 1 and env["result"]["status"] == "rejected" and env["result"]["applied"] is False
    assert env["result"]["issues"][0]["code"] == "NF-CAND-022"
    assert (root2 / TARGET_REL).read_text(encoding="utf-8") == TARGET_TEXT
    assert not (root2 / "candidates" / "acceptances").exists()
    # 任务未被改时同流程可接受
    root3 = _fresh(tmp_path, "root3")
    task3 = _make_task(core, root3)
    rg3 = _submit(core, root3, outputs=[TASK_GOOD], labels=["task-good"], origin=_origin(), task_id=task3["task_id"])
    acc3 = _accept(core, root3, rg3["candidate_ids"][0])
    assert acc3["applied"] is True and (root3 / TARGET_REL).read_text(encoding="utf-8") == TASK_GOOD["text"]
    assert (root3 / "candidates" / "acceptances" / f"{rg3['candidate_ids'][0]}.json").is_file()


# ---------------------------------------------------------------- q8

def test_q08_valid_accept_writes_acceptance_and_applies_target(core, tmp_path):
    root = _fresh(tmp_path)
    tgt = root / TARGET_REL
    res = _submit(core, root)
    bid = res["batch_id"]; cids = res["candidate_ids"]
    acc = _accept(core, root, cids[0])
    _js("nf-candidate-operation", acc)
    assert acc["ok"] is True and acc["applied"] is True and acc["status"] == "accepted" and acc["already"] is False and acc["changed"] is True
    assert acc["acceptance_id"] == "ca_" + acc["acceptance_digest"][:16]
    assert acc["applied_digest"] == _sha_bytes(OUT1["text"].encode("utf-8"))
    assert tgt.read_text(encoding="utf-8") == OUT1["text"], "accept 后 target 应等于 output.text"
    assert _sha_bytes(tgt.read_bytes()) == acc["applied_digest"]
    # 接受记录字段/摘要/绑定
    acc_path = root / "candidates" / "acceptances" / f"{cids[0]}.json"
    assert acc_path.is_file()
    rec = _load(acc_path)
    _js("nf-candidate-acceptance", rec)
    assert rec["acceptance_id"] == acc["acceptance_id"] and rec["acceptance_digest"] == acc["acceptance_digest"]
    body = {k: v for k, v in rec.items() if k not in ("acceptance_id", "acceptance_digest", "accepted_at", "by", "reason")}
    assert rec["acceptance_digest"] == _digest(body)
    assert rec["candidate_id"] == cids[0] and rec["batch_id"] == bid and rec["revision"] == 1
    assert rec["output_digest"] == _digest(OUT1) and rec["applied_digest"] == acc["applied_digest"]
    assert rec["target"] == {"path": TARGET_REL, "baseline_digest": _sha_bytes(TARGET_TEXT.encode("utf-8")), "applied_digest": acc["applied_digest"]}
    assert rec["model"] == {"provider": "acme", "name": "model-a", "id": "v1", "note": "e2e"}
    assert rec["task_id"] is None and rec["origin_digest"] == _digest(res["batch"]["origin"])
    # 候选项更新：status accepted + applied_digest + acceptance_id；摘要重算
    batch = _load(root / "candidates" / "batches" / f"{bid}.json")
    it = batch["items"][0]
    assert it["status"] == "accepted" and it["acceptance_id"] == acc["acceptance_id"] and it["applied_digest"] == acc["applied_digest"]
    assert it["accepted_at"] == AT2 and it["accepted_by"] == "pytest" and it["decision"]["action"] == "accepted"
    assert it["item_digest"] == _digest({k: v for k, v in it.items() if k != "item_digest"})
    assert batch["batch_digest"] == _digest({k: v for k, v in batch.items() if k != "batch_digest"})
    assert batch["items"][1]["status"] == "pending"
    # 同批第二候选：target 已变 → stale 零写（NF-CAND-020）
    t_after = _tree(root)
    env = _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cids[1], "confirm": True, "reason": "second", "at": AT3}, "NF-CAND-020")
    assert env["exit"] == 3
    assert _tree(root) == t_after and tgt.read_text(encoding="utf-8") == OUT1["text"]
    # show / verify / list 视图
    show = _ok(core, "candidate-show", {"root": str(root), "candidate_id": cids[0]})
    assert show["valid"] is True and show["status"] == "accepted" and show["acceptance_valid"] is True
    assert show["acceptance"]["acceptance_id"] == acc["acceptance_id"]
    assert show["current_target_digest"] == acc["applied_digest"]
    ver = _ok(core, "candidate-verify", {"root": str(root)})
    _js("nf-candidate-verify", ver)
    assert ver["ok"] is True and ver["checked"] == 2 and ver["issues"] == []
    assert ver["verify_digest"] == _digest({k: v for k, v in ver.items() if k != "verify_digest"})
    itemrep = [i for b in ver["batches"] for i in b["items"] if i["candidate_id"] == cids[0]][0]
    assert itemrep["status"] == "accepted" and itemrep["valid"] is True and itemrep["acceptance_ok"] is True and itemrep["target_matches_applied"] is True
    lst = _ok(core, "candidate-list", {"root": str(root)})
    assert lst["batches"][0]["counts"]["accepted"] == 1 and lst["batches"][0]["counts"]["pending"] == 1
    assert [c for c in lst["candidates"] if c["candidate_id"] == cids[0]][0]["accepted"] is True
    # diff 仍可查看（status accepted，baseline 是接受前快照）
    d = _ok(core, "candidate-diff", {"root": str(root), "candidate_id": cids[0]})
    assert d["status"] == "accepted" and d["after"] == OUT1["text"] and d["current_target_digest"] == acc["applied_digest"]


# ---------------------------------------------------------------- q9

def test_q09_idempotent_replay_digests_and_readonly_consistency(core, tmp_path):
    root = _fresh(tmp_path)
    req = {"root": str(root), "target": TARGET_REL, "outputs": [OUT1, OUT2], "labels": ["primary", "alt"], "origin": _origin(), "at": AT, "by": "pytest"}
    r1 = _ok(core, "candidate-submit", req)
    tree1 = _tree(root)
    r2 = _ok(core, "candidate-submit", req)
    assert r2["already"] is True and r2["changed"] is False and r2["batch_id"] == r1["batch_id"]
    assert r2["batch_digest"] == r1["batch_digest"] and r2["candidate_ids"] == r1["candidate_ids"]
    assert r2["receipt_digest"] == _digest({k: v for k, v in r2.items() if k != "receipt_digest"})
    assert _tree(root) == tree1, "幂等 submit 重放不应重写文件"
    # 同 batch_id 异内容：同 outputs 但不同 labels → 仍同 batch_id（labels 不进 id）？核对：labels 不进 seed → 同 id 异内容 → NF-CAND-010
    env = _fail(core, "candidate-submit", {**req, "labels": ["changed", "alt"]}, "NF-CAND-010")
    assert _tree(root) == tree1
    # 同 target 不同 outputs → 新 batch（不同 batch_id）
    r3 = _submit(core, root, outputs=[{"text": "# Title\n\nThird line.\n"}], labels=["third"])
    assert r3["batch_id"] != r1["batch_id"] and (root / "drafts/article.md").read_text(encoding="utf-8") == TARGET_TEXT
    cid = r1["candidate_ids"][0]
    acc1 = _accept(core, root, cid)
    tree2 = _tree(root)
    acc2 = _ok(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "confirm": True, "reason": "again", "at": AT3, "by": "pytest2"})
    assert acc2["already"] is True and acc2["changed"] is False and acc2["applied"] is False
    assert acc2["acceptance_id"] == acc1["acceptance_id"] and acc2["acceptance_digest"] == acc1["acceptance_digest"]
    assert acc2["applied_digest"] == acc1["applied_digest"] and acc2["candidate"]["status"] == "accepted"
    assert acc2["receipt_digest"] == _digest({k: v for k, v in acc2.items() if k != "receipt_digest"})
    assert _tree(root) == tree2, "幂等 accept 重放不应改写 target/候选区"
    # 接受记录与候选区摘要稳定
    rec = _load(root / "candidates" / "acceptances" / f"{cid}.json")
    assert rec["acceptance_digest"] == acc1["acceptance_digest"]
    batch = _load(root / "candidates" / "batches" / f"{r1['batch_id']}.json")
    assert batch["batch_digest"] == acc1["batch_digest"]
    assert batch["items"][0]["item_digest"] == _digest({k: v for k, v in batch["items"][0].items() if k != "item_digest"})
    # 只读 verify 幂等（同 root 同状态 → 同 verify_digest）
    v1 = _ok(core, "candidate-verify", {"root": str(root)})
    v2 = _ok(core, "candidate-verify", {"root": str(root)})
    assert v1["verify_digest"] == v2["verify_digest"] and v1["ok"] is True
    l1 = _ok(core, "candidate-list", {"root": str(root)})
    l2 = _ok(core, "candidate-list", {"root": str(root)})
    assert l1["list_digest"] == l2["list_digest"] and l1["count"] == 3


# ---------------------------------------------------------------- q10

def test_q10_reject_no_source_revise_history_and_needs_revision(core, tmp_path):
    root = _fresh(tmp_path)
    tgt = root / TARGET_REL
    res = _submit(core, root, outputs=[OUT1, OUT2, {"text": "# Title\n\nThird body.\n"}], labels=["a", "b", "c"])
    bid = res["batch_id"]; cids = res["candidate_ids"]
    # reject 不进源
    rej = _ok(core, "candidate-reject", {"root": str(root), "candidate_id": cids[0], "reason": "not good", "at": AT2, "by": "pytest"})
    _js("nf-candidate-operation", rej)
    assert rej["action"] == "reject" and rej["status"] == "rejected" and rej["changed"] is True and rej["applied"] is False
    assert tgt.read_text(encoding="utf-8") == TARGET_TEXT and not (root / "candidates" / "acceptances").exists()
    _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cids[0], "confirm": True, "reason": "x", "at": AT2}, "NF-CAND-009")
    rej2 = _ok(core, "candidate-reject", {"root": str(root), "candidate_id": cids[0], "reason": "again", "at": AT3})
    assert rej2["already"] is True and rej2["changed"] is False and rej2["status"] == "rejected"
    # revise 带新输出 → revision 2 + history 留旧版本 → pending → accept 用新文本
    new_out = {"text": "# Title\n\nRevised body line.\n"}
    rev = _ok(core, "candidate-revise", {"root": str(root), "candidate_id": cids[1], "output": new_out, "reason": "rewrite", "at": AT2, "by": "pytest"})
    _js("nf-candidate-operation", rev)
    assert rev["action"] == "revise" and rev["status"] == "pending" and rev["revision"] == 2 and rev["history_count"] == 1 and rev["changed"] is True
    it = rev["candidate"]
    assert it["revision"] == 2 and it["output"] == new_out and it["output_digest"] == _digest(new_out)
    assert len(it["history"]) == 1
    h = it["history"][0]
    assert h["revision"] == 1 and h["status"] == "pending" and h["output"] == OUT2 and h["output_digest"] == _digest(OUT2)
    assert h["archived_at"] == AT2 and h["archived_by"] == "pytest" and h["reason"] == "rewrite"
    assert rev["diff"]["changed"] is True and rev["diff"]["stats"]["added"] == 1 and rev["diff"]["stats"]["removed"] == 1
    assert tgt.read_text(encoding="utf-8") == TARGET_TEXT, "revise 不得改 target"
    show = _ok(core, "candidate-show", {"root": str(root), "candidate_id": cids[1]})
    assert show["valid"] is True and show["candidate"]["history"][0]["output"] == OUT2
    # revise 前旧版本不能接受：已改用新版本接受 → target = revised 文本
    acc = _accept(core, root, cids[1])
    assert acc["applied"] is True and tgt.read_text(encoding="utf-8") == new_out["text"]
    batch = _load(root / "candidates" / "batches" / f"{bid}.json")
    itb = [i for i in batch["items"] if i["candidate_id"] == cids[1]][0]
    assert itb["status"] == "accepted" and itb["revision"] == 2 and len(itb["history"]) == 1 and itb["acceptance_id"] == acc["acceptance_id"]
    rec = _load(root / "candidates" / "acceptances" / f"{cids[1]}.json")
    assert rec["revision"] == 2 and rec["output_digest"] == _digest(new_out) and rec["applied_digest"] == acc["applied_digest"]
    ver = _ok(core, "candidate-verify", {"root": str(root)})
    assert ver["ok"] is True, ver["issues"]
    # revise 已 accepted → NF-CAND-009
    _fail(core, "candidate-revise", {"root": str(root), "candidate_id": cids[1], "output": OUT1, "reason": "x", "at": AT3}, "NF-CAND-009")
    # needs_revision：不带 output → 不改 revision；accept 拒绝；再 revise 出 output → pending → 接受
    root2 = _fresh(tmp_path, "root2")
    res2 = _submit(core, root2, outputs=[OUT1], labels=["only"])
    cid2 = res2["candidate_ids"][0]
    nr = _ok(core, "candidate-revise", {"root": str(root2), "candidate_id": cid2, "reason": "please clarify", "at": AT2})
    assert nr["status"] == "needs_revision" and nr["revision"] == 1 and nr["history_count"] == 0 and nr["changed"] is True
    _fail(core, "candidate-accept", {"root": str(root2), "candidate_id": cid2, "confirm": True, "reason": "x", "at": AT3}, "NF-CAND-009")
    nr2 = _ok(core, "candidate-revise", {"root": str(root2), "candidate_id": cid2, "reason": "still unclear", "at": AT3})
    assert nr2["already"] is True and nr2["changed"] is False and nr2["status"] == "needs_revision"
    rev2 = _ok(core, "candidate-revise", {"root": str(root2), "candidate_id": cid2, "output": OUT2, "reason": "clarified", "at": AT4})
    assert rev2["status"] == "pending" and rev2["revision"] == 2 and rev2["history_count"] == 1
    acc2 = _accept(core, root2, cid2)
    assert acc2["applied"] is True and (root2 / TARGET_REL).read_text(encoding="utf-8") == OUT2["text"]
    # accepted 不能 reject；revise accepted 已测；reject discarded 见 q11


# ---------------------------------------------------------------- q11

def test_q11_discard_whole_batch_keeps_accepted_and_is_idempotent(core, tmp_path):
    root = _fresh(tmp_path)
    tgt = root / TARGET_REL
    res = _submit(core, root, outputs=[OUT1, OUT2, {"text": "# Title\n\nThird.\n"}, {"text": "# Title\n\nFourth.\n"}], labels=["a", "b", "c", "d"])
    bid = res["batch_id"]; cids = res["candidate_ids"]
    acc = _accept(core, root, cids[0])
    assert tgt.read_text(encoding="utf-8") == OUT1["text"]
    _ok(core, "candidate-reject", {"root": str(root), "candidate_id": cids[1], "reason": "rejected", "at": AT2})
    # c2 保持 pending；c3 → needs_revision
    _ok(core, "candidate-revise", {"root": str(root), "candidate_id": cids[3], "reason": "needs rework", "at": AT3})
    # 无驳回时 accepted 不能 reject
    _fail(core, "candidate-reject", {"root": str(root), "candidate_id": cids[0], "reason": "x", "at": AT3}, "NF-CAND-009")
    before_discard = _tree(root)
    d = _ok(core, "candidate-discard", {"root": str(root), "batch_id": bid, "reason": "drop the rest", "at": AT4, "by": "pytest"})
    _js("nf-candidate-operation", d)
    assert d["action"] == "discard" and d["ok"] is True and d["changed"] is True and d["already"] is False
    assert sorted(d["discarded_ids"]) == sorted([cids[2], cids[3]]), d["discarded_ids"]
    assert sorted(d["kept_ids"]) == sorted([cids[0], cids[1]])
    assert d["accepted_ids"] == [cids[0]]
    # 整批一次丢弃只改候选区 batch 文件；target 不动
    after_discard = _tree(root)
    changed_files = [k for k in after_discard if after_discard[k] != before_discard.get(k)]
    assert changed_files == [f"candidates/batches/{bid}.json"], changed_files
    assert tgt.read_text(encoding="utf-8") == OUT1["text"]
    batch = _load(root / "candidates" / "batches" / f"{bid}.json")
    st = {it["candidate_id"]: it["status"] for it in batch["items"]}
    assert st == {cids[0]: "accepted", cids[1]: "rejected", cids[2]: "discarded", cids[3]: "discarded"}
    assert batch["status"] == "closed"
    assert batch["items"][0]["acceptance_id"] == acc["acceptance_id"] and batch["items"][0]["applied_digest"] == acc["applied_digest"]
    assert batch["items"][2]["decision"]["action"] == "discard"
    assert batch["batch_digest"] == _digest({k: v for k, v in batch.items() if k != "batch_digest"})
    rec = _load(root / "candidates" / "acceptances" / f"{cids[0]}.json")
    assert rec["acceptance_digest"] == acc["acceptance_digest"], "discard 不得动已 accepted 的接受记录"
    # discarded 不能再 accept/reject/revise
    _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cids[2], "confirm": True, "reason": "x", "at": AT4}, "NF-CAND-009")
    _fail(core, "candidate-reject", {"root": str(root), "candidate_id": cids[2], "reason": "x", "at": AT4}, "NF-CAND-009")
    _fail(core, "candidate-revise", {"root": str(root), "candidate_id": cids[3], "output": OUT1, "reason": "x", "at": AT4}, "NF-CAND-009")
    # 再 discard 幂等
    tree_now = _tree(root)
    d2 = _ok(core, "candidate-discard", {"root": str(root), "batch_id": bid, "reason": "again", "at": AT4})
    assert d2["already"] is True and d2["changed"] is False and d2["discarded_ids"] == [] and d2["changed"] is False
    assert sorted(d2["kept_ids"]) == sorted(cids) and d2["accepted_ids"] == [cids[0]]
    assert _tree(root) == tree_now
    # verify/list：accepted 仍有效；全部状态一致
    ver = _ok(core, "candidate-verify", {"root": str(root)})
    assert ver["ok"] is True and ver["checked"] == 4, ver["issues"]
    lst = _ok(core, "candidate-list", {"root": str(root)})
    assert lst["batches"][0]["counts"] == {"pending": 0, "accepted": 1, "rejected": 1, "needs_revision": 0, "discarded": 2, "needs_evidence": 0}
    # discard 缺 reason → 031 零写
    _fail(core, "candidate-discard", {"root": str(root), "batch_id": bid, "reason": " ", "at": AT4}, "NF-CAND-031")


# ---------------------------------------------------------------- q12

def test_q12_stale_baseline_and_tamper_detection(core, tmp_path):
    root = _fresh(tmp_path)
    res = _submit(core, root)
    bid = res["batch_id"]; cids = res["candidate_ids"]
    # target 外部变化 → stale：accept 拒绝 exit 3 零写；diff stale=true；verify 仍 ok（候选未被改）
    changed_text = "# Title\n\nSomeone else changed it.\n"
    (root / TARGET_REL).write_text(changed_text, encoding="utf-8")
    cur = _sha_bytes((root / TARGET_REL).read_bytes())
    tree_before = _tree(root)
    env = _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cids[0], "confirm": True, "reason": "x", "at": AT2}, "NF-CAND-020")
    assert env["exit"] == 3
    assert _tree(root) == tree_before, "stale accept 必须零写"
    assert (root / TARGET_REL).read_text(encoding="utf-8") == changed_text
    assert not (root / "candidates" / "acceptances").exists()
    d = _ok(core, "candidate-diff", {"root": str(root), "candidate_id": cids[0]})
    assert d["stale"] is True and d["current_target_digest"] == cur and d["baseline_digest"] != cur
    assert d["baseline_digest"] == _sha_bytes(TARGET_TEXT.encode("utf-8"))
    # revise 不 rebase baseline：revise 后仍 stale
    rev = _ok(core, "candidate-revise", {"root": str(root), "candidate_id": cids[0], "output": OUT2, "reason": "new attempt", "at": AT2})
    assert rev["status"] == "pending" and rev["revision"] == 2
    _fail(core, "candidate-accept", {"root": str(root), "candidate_id": cids[0], "confirm": True, "reason": "still stale", "at": AT3}, "NF-CAND-020")
    # 整批 discard 旧基线候选（不改 target），在新 baseline 上重新提交 → 接受成功
    disc = _ok(core, "candidate-discard", {"root": str(root), "batch_id": bid, "reason": "baseline moved", "at": AT3})
    assert sorted(disc["discarded_ids"]) == sorted(cids) and (root / TARGET_REL).read_text(encoding="utf-8") == changed_text
    new_out = {"text": "# Title\n\nFresh baseline candidate.\n"}
    r2 = _submit(core, root, outputs=[new_out], labels=["fresh"])
    assert r2["batch"]["target"]["baseline_digest"] == cur
    acc = _accept(core, root, r2["candidate_ids"][0])
    assert acc["applied"] is True and (root / TARGET_REL).read_text(encoding="utf-8") == new_out["text"]
    # ---- tamper candidate batch：改 label（内容）不改摘要
    root2 = _fresh(tmp_path, "tamper")
    r = _submit(core, root2)
    bid2 = r["batch_id"]; cids2 = r["candidate_ids"]
    bp = root2 / "candidates" / "batches" / f"{bid2}.json"
    raw = _load(bp); raw["items"][0]["label"] = "tampered"; _write(bp, raw)
    _fail(core, "candidate-show", {"root": str(root2), "candidate_id": cids2[0]}, "NF-CAND-007")
    _fail(core, "candidate-diff", {"root": str(root2), "candidate_id": cids2[0]}, "NF-CAND-007")
    _fail(core, "candidate-accept", {"root": str(root2), "candidate_id": cids2[0], "confirm": True, "reason": "x", "at": AT2}, "NF-CAND-007")
    envv = _fail(core, "candidate-verify", {"root": str(root2)}, "NF-CAND-007")
    assert envv["exit"] == 1 and envv["result"]["ok"] is False
    assert any(i["code"] == "NF-CAND-007" for i in envv["result"]["issues"])
    assert envv["result"]["batches"][0]["valid"] is False
    lst = _ok(core, "candidate-list", {"root": str(root2)})
    assert lst["count"] == 0 and len(lst["invalid"]) == 1 and lst["invalid"][0]["code"] == "NF-CAND-007"
    assert lst["invalid"][0]["path"] == f"candidates/batches/{bid2}.json"
    # 改 output 不改 digest → 007；改 batch_digest 复算？随机改 batch_digest → 007；改 item_digest → 007
    for mutate in (
        lambda x: x["items"][0].__setitem__("output", {"text": "evil"}),
        lambda x: x.__setitem__("batch_digest", "0" * 64),
        lambda x: x["items"][0].__setitem__("item_digest", "0" * 64),
    ):
        r2t = _fresh(tmp_path, f"tamper-{id(mutate)}")
        rr = _submit(core, r2t)
        bp2 = r2t / "candidates" / "batches" / f"{rr['batch_id']}.json"
        doc = _load(bp2); mutate(doc); _write(bp2, doc)
        _fail(core, "candidate-accept", {"root": str(r2t), "candidate_id": rr["candidate_ids"][0], "confirm": True, "reason": "x", "at": AT2}, "NF-CAND-007")
        assert not (r2t / "candidates" / "acceptances").exists()
    # 非法 JSON 批次 → 008；list invalid 008
    badroot = _fresh(tmp_path, "badjson")
    (badroot / "candidates" / "batches").mkdir(parents=True)
    (badroot / "candidates" / "batches" / ("cb_" + "1" * 16 + ".json")).write_text("{not json", encoding="utf-8")
    _fail(core, "candidate-show", {"root": str(badroot), "batch_id": "cb_" + "1" * 16}, "NF-CAND-008")
    lstb = _ok(core, "candidate-list", {"root": str(badroot)})
    assert lstb["count"] == 0 and lstb["invalid"] and lstb["invalid"][0]["code"] == "NF-CAND-008"
    # ---- tamper acceptance record
    root3 = _fresh(tmp_path, "acc-tamper")
    r3 = _submit(core, root3)
    cid3 = r3["candidate_ids"][0]
    acc3 = _accept(core, root3, cid3)
    ap = root3 / "candidates" / "acceptances" / f"{cid3}.json"
    rec = _load(ap); rec["applied_digest"] = "f" * 64; _write(ap, rec)
    envv = _fail(core, "candidate-verify", {"root": str(root3)}, "NF-CAND-040")
    assert envv["exit"] == 1 and any(i["code"] == "NF-CAND-040" for i in envv["result"]["issues"])
    _fail(core, "candidate-accept", {"root": str(root3), "candidate_id": cid3, "confirm": True, "reason": "replay", "at": AT3}, "NF-CAND-040")
    sh = _ok(core, "candidate-show", {"root": str(root3), "candidate_id": cid3})
    assert sh["valid"] is False and sh["acceptance_valid"] is False and sh["acceptance"] is None
    assert any(i["code"] == "NF-CAND-040" for i in sh["issues"]), sh["issues"]
    ap.unlink()
    envv = _fail(core, "candidate-verify", {"root": str(root3)}, "NF-CAND-040")
    assert any(i["code"] == "NF-CAND-040" for i in envv["result"]["issues"])
    _fail(core, "candidate-accept", {"root": str(root3), "candidate_id": cid3, "confirm": True, "reason": "replay", "at": AT3}, "NF-CAND-040")
    # 非 accepted 项却有接受记录 → verify NF-CAND-040
    root4 = _fresh(tmp_path, "acc-orphan")
    r4 = _submit(core, root4)
    cid4 = r4["candidate_ids"][0]
    (root4 / "candidates" / "acceptances").mkdir(parents=True)
    import shutil as _sh
    _sh.copy2(ap, root4 / "candidates" / "acceptances" / f"{cid4}.json") if ap.exists() else None
    # 用刚接受的记录内容复制（candidate_id 不符也会被 040 拦），改用同 candidate_id 的伪造记录
    (root4 / "candidates" / "acceptances" / f"{cid4}.json").write_text(json.dumps({"schema": "nf-candidate-acceptance/1"}), encoding="utf-8")
    envv = _fail(core, "candidate-verify", {"root": str(root4)}, "NF-CAND-040")
    assert any(i["code"] == "NF-CAND-040" for i in envv["result"]["issues"])


# ---------------------------------------------------------------- q13

def test_q13_cli_flow_consent_matrix_and_same_digest(core, tmp_path):
    root_cli = _fresh(tmp_path, "cli-root")
    root_core = _fresh(tmp_path, "core-root")
    out1 = _write(tmp_path / "out1.json", OUT1)
    out2 = _write(tmp_path / "out2.json", OUT2)
    ctx_digest = _digest(_context())
    ctx_file = _write(tmp_path / "context.json", _context())
    # CLI submit：先缺 actor/上下文摘要 → 拒（零写）
    env = _cli_err("candidate", "submit", TARGET_REL, str(out1), "--root", str(root_cli), "--actor", "agent:cli")
    assert env["error"]["code"] == "NF-CAND-001"
    assert not (root_cli / "candidates").exists()
    cli_sub = _cli_ok("candidate", "submit", TARGET_REL, str(out1), str(out2), "--root", str(root_cli),
                      "--actor", "agent:pytest", "--model-provider", "acme", "--model-name", "model-a", "--model-id", "v1", "--model-note", "e2e",
                      "--context-file", str(ctx_file), "--input-ref", "source:src_1:" + "a" * 64,
                      "--label", "primary", "--label", "alt", "--at", AT, "--by", "pytest")
    _js("nf-candidate-operation", cli_sub)
    assert cli_sub["action"] == "submit" and cli_sub["already"] is False
    assert (root_cli / TARGET_REL).read_text(encoding="utf-8") == TARGET_TEXT
    # core 同请求（另 root）→ 同 batch_id/candidate_ids/batch_digest
    core_sub = _submit(core, root_core)
    assert cli_sub["batch_id"] == core_sub["batch_id"]
    assert cli_sub["candidate_ids"] == core_sub["candidate_ids"]
    assert cli_sub["batch_digest"] == core_sub["batch_digest"]
    assert cli_sub["batch"]["origin"] == core_sub["batch"]["origin"]
    cids = cli_sub["candidate_ids"]; bid = cli_sub["batch_id"]
    # CLI list/show/diff/verify == core 同 root 同摘要
    l_cli = _cli_ok("candidate", "list", "--root", str(root_cli))
    l_core = _ok(core, "candidate-list", {"root": str(root_cli)})
    assert l_cli["list_digest"] == l_core["list_digest"] and l_cli["count"] == 2
    sh_cli = _cli_ok("candidate", "show", cids[0], "--root", str(root_cli))
    sh_core = _ok(core, "candidate-show", {"root": str(root_cli), "candidate_id": cids[0]})
    assert sh_cli["show_digest"] == sh_core["show_digest"] and sh_cli["valid"] is True
    df_cli = _cli_ok("candidate", "diff", cids[0], "--root", str(root_cli))
    df_core = _ok(core, "candidate-diff", {"root": str(root_cli), "candidate_id": cids[0]})
    assert df_cli["diff_digest"] == df_core["diff_digest"] and df_cli["diff"]["hunks"]
    vf_cli = _cli_ok("candidate", "verify", "--root", str(root_cli))
    vf_core = _ok(core, "candidate-verify", {"root": str(root_cli)})
    assert vf_cli["verify_digest"] == vf_core["verify_digest"] and vf_cli["ok"] is True
    # CLI accept 闸：无 --confirm → 030 exit 3；空 reason → 031；零写
    tree0 = _tree(root_cli)
    env = _cli_err("candidate", "accept", cids[0], "--root", str(root_cli), "--reason", "cli accept")
    assert env["error"]["code"] == "NF-CAND-030" and env["exit"] == 3
    env = _cli_err("candidate", "accept", cids[0], "--root", str(root_cli), "--confirm", "--reason", "  ")
    assert env["error"]["code"] == "NF-CAND-031" and env["exit"] == 3
    assert _tree(root_cli) == tree0
    # CLI accept 成功 → 与 core accept 同 acceptance_digest/id
    cli_acc = _cli_ok("candidate", "accept", cids[0], "--root", str(root_cli), "--confirm", "--reason", "e2e accept", "--by", "pytest", "--at", AT2)
    core_acc = _accept(core, root_core, core_sub["candidate_ids"][0])
    assert cli_acc["acceptance_id"] == core_acc["acceptance_id"] and cli_acc["acceptance_digest"] == core_acc["acceptance_digest"]
    assert cli_acc["applied_digest"] == core_acc["applied_digest"] and cli_acc["batch_digest"] == core_acc["batch_digest"]
    assert cli_acc["receipt_digest"] == core_acc["receipt_digest"]
    assert (root_cli / TARGET_REL).read_text(encoding="utf-8") == OUT1["text"]
    # CLI reject 第二候选 → rejected；CLI revise 需新输出文件；CLI discard 整批
    rej = _cli_ok("candidate", "reject", cids[1], "--root", str(root_cli), "--reason", "no", "--by", "pytest", "--at", AT3)
    assert rej["status"] == "rejected" and rej["changed"] is True
    nr = _cli_ok("candidate", "revise", cids[1], "--root", str(root_cli), "--reason", "needs rework", "--at", AT3)
    assert nr["status"] == "needs_revision" and nr["revision"] == 1
    rev = _cli_ok("candidate", "revise", cids[1], str(out1), "--root", str(root_cli), "--reason", "revised", "--at", AT4)
    assert rev["status"] == "pending" and rev["revision"] == 2 and rev["history_count"] == 1
    disc = _cli_ok("candidate", "discard", bid, "--root", str(root_cli), "--reason", "drop pending", "--at", AT4)
    assert disc["discarded_ids"] == [cids[1]] and disc["accepted_ids"] == [cids[0]] and disc["changed"] is True
    assert (root_cli / TARGET_REL).read_text(encoding="utf-8") == OUT1["text"]
    # CLI 接受 rejected 候选 → NF-CAND-009 exit 3
    env = _cli_err("candidate", "accept", cids[1], "--root", str(root_cli), "--confirm", "--reason", "x")
    assert env["error"]["code"] == "NF-CAND-009" and env["exit"] == 3
    # CLI verify 指定候选 == core
    vf_c = _cli_ok("candidate", "verify", cids[0], "--root", str(root_cli))
    vf_k = _ok(core, "candidate-verify", {"root": str(root_cli), "candidate_id": cids[0]})
    assert vf_c["verify_digest"] == vf_k["verify_digest"] and vf_c["ok"] is True
    # consent/权限矩阵：写 op 全部 fs_write+edit+consent_required；读 op 全部 none
    reg = _load(REPO / "app" / "capability-registry.json")
    by = {e["name"]: e for e in reg["entries"]}
    for op in READ_OPS:
        cap = _cli_ok("cap", "show", op)
        e = by[op]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and e["input_schema"]["additionalProperties"] is False
        assert cap["entry"]["side_effect"] == "none"
    for op in WRITE_OPS:
        cap = _cli_ok("cap", "show", op)
        e = by[op]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert e["annotations"]["readOnlyHint"] is False and e["input_schema"]["additionalProperties"] is False
        assert cap["entry"]["capability"] == "edit" and cap["entry"]["consent_required"] is True
    # 无 grant 的 MCP 写拒绝由 desktop/tests/test_mcp_ops.py::TestCandidateMcp 覆盖（MCP runtime 统一 consent+grant）


# ---------------------------------------------------------------- q14

def test_q14_studio_static_accessibility_performance_and_regression(core, tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    win = REPO / "app" / "windows" / "src"
    svc = (win / "NFStudio.App.Core" / "CandidatesService.cs").read_text(encoding="utf-8")
    assert "class CandidatesService" in svc and "confirm" in svc and "reason" in svc and "_home" in svc
    for op in READ_OPS + WRITE_OPS:
        assert f'"{op}"' in svc, f"CandidatesService 未调 {op}"
    xaml = (win / "NFStudio.App" / "Pages" / "CandidatesPage.xaml").read_text(encoding="utf-8")
    cs = (win / "NFStudio.App" / "Pages" / "CandidatesPage.xaml.cs").read_text(encoding="utf-8")
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(win / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    copy_keys = sorted(set(re.findall(r'UxText\.(?:Get|Format)\("([^"]+)"', cs)))
    assert copy_keys and all(k in zh for k in copy_keys), "CandidatesPage resw keys missing"
    copy_text = "\n".join(zh[k] for k in copy_keys)
    assert xaml.count("AutomationProperties.Name=") >= 12
    assert "AutomationProperties.LiveSetting" in xaml
    assert xaml.count("AccessKey=") >= 6 and xaml.count("TabIndex=") >= 8
    for k in ("候选区", "对照", "已接受", "已拒绝", "issues", "path", "fix", "model", "history", "origin", "diff", "NF-CAND-030", "NF-CAND-020", "整批丢弃", "保留"):
        assert k in xaml or k in cs or k in copy_text, k
    for k in ("OnPageKeyDown", "VirtualKey.Escape", "VirtualKey.Enter", "ShowIssues", "ShowItem", "ShowProvenance", "RenderDiff",
              "[NF-CAND-030]", "[NF-CAND-031]", "[ACCEPTED 已接受]", "[REJECTED 已拒绝]",
              "OnList", "OnSubmit", "OnShow", "OnDiff", "OnVerify", "OnAccept", "OnReject", "OnRevise", "OnDiscard"):
        assert k in cs or k in copy_text, k
    appsvc = "\n".join((win / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "CandidatesService? Candidates" in appsvc and "new CandidatesService(_client, home)" in appsvc and "_next.Candidates = new CandidatesService(_client, home);" in appsvc
    mwx = (win / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "CandidatesNav" in mwx and "OnCandidates" in mwx
    assert "OnCandidates" in mwcs and "typeof(CandidatesPage)" in mwcs
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "WinUI 构建 / UI smoke / 屏幕读屏器" in cli_doc and "未跑" in cli_doc
    assert "WinUI 构建 / UI smoke / 屏幕读屏器未跑" in contract
    # 性能：30 次 submit（2 候选/批）+ list + 20 次 diff + accept
    root = _fresh(tmp_path, "perf")
    times = []
    for i in range(30):
        outs = [{"text": f"# Title {i}\n\nNew body line {i}.\n"}, {"text": f"# Title {i}\n\nAlt body {i}.\n"}]
        t0 = time.perf_counter()
        r = _ok(core, "candidate-submit", {"root": str(root), "target": TARGET_REL, "outputs": outs, "labels": ["a", "b"], "origin": _origin(), "at": AT, "by": "pytest"})
        times.append(time.perf_counter() - t0)
        assert r["candidate_ids"]
    times.sort()
    p95 = times[int(len(times) * 0.95) - 1]
    perf_results.append(perf_gate.check_samples("v6_46_e2e.p95.p95", budget_ms=800.0, metric="p95", samples_ms=[(p95) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    lst = _ok(core, "candidate-list", {"root": str(root)})
    list_total = time.perf_counter() - t0
    assert lst['count'] == 60 and lst['invalid'] == [], (lst['count'], list_total)
    perf_results.append(perf_gate.check_samples("v6_46_e2e.list_total.max", budget_ms=10000.0, metric="max", samples_ms=[(list_total) * 1000.0], environment=_perf_env))
    cid = lst["candidates"][0]["candidate_id"]
    dtimes = []
    for _ in range(20):
        t0 = time.perf_counter()
        _ok(core, "candidate-diff", {"root": str(root), "candidate_id": cid})
        dtimes.append(time.perf_counter() - t0)
    dtimes.sort()
    dp95 = dtimes[int(len(dtimes) * 0.95) - 1]
    perf_results.append(perf_gate.check_samples("v6_46_e2e.dp95.p95", budget_ms=800.0, metric="p95", samples_ms=[(dp95) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    acc = _accept(core, root, cid)
    accept_total = time.perf_counter() - t0
    assert acc['applied'] is True, accept_total
    perf_results.append(perf_gate.check_samples("v6_46_e2e.accept_total.max", budget_ms=5000.0, metric="max", samples_ms=[(accept_total) * 1000.0], environment=_perf_env))
    # 回归：既有核心面摘要不变（只做最小接线：slot_task.rs 未改，assembly_diff 仅把 line_diff_value 改 pub(crate)）
    ft = _ok(core, "form-template-list", {"root": str(root)})
    assert ft["registry_digest"] == "6a586f5a3f0643196ad2ebedbc8c4bb5e97ccfbbd6643c45878b6f5de87624c3"
    assert ft["forms_registry_digest"] == "386f47da00b6fa3fb675d17ac8cc4458434fa9b19acc7353afd067606d0543a3"
    tpl = next(t for t in ft["templates"] if t["id"] == "tmpl_cards_start")
    assert tpl["template_digest"] == T_CARDS
    forms = _ok(core, "form-list", {"root": str(root)})
    assert next(f for f in forms["forms"] if f["id"] == "cards")["form_digest"] == F_CARDS
    rv = _ok(core, "var-resolve", {"variables": [{"name": "today", "kind": "date", "timezone": "Asia/Shanghai"}], "at": "2026-12-18T00:30:00+08:00"})
    assert rv["schema"] == "nf-runtime-variables/1" and rv["variables"][0]["value"] == "2026-12-18"
    slots = _ok(core, "slot-task-slots", {"root": str(root)})
    assert slots["count"] == 11
    # V6-45 语义未改：slot-task submit/accept 原路径仍工作
    r45 = _ok(core, "slot-task-submit", {"root": str(root), "task": _task_draft(), "output": TASK_GOOD, "model": {"provider": "acme", "name": "m45"}})
    assert r45["status"] == "accepted" and r45["schema"] == "nf-slot-task-submission/1"
    stems = sorted(p.name[:-len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383
    print(f"[V6-46 perf] submit p95={p95:.3f}s total30={sum(times):.2f}s; list60={list_total:.3f}s; diff p95={dp95:.3f}s; accept={accept_total:.3f}s")
    perf_gate.enforce(perf_results)
