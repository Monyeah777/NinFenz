"""V6-47 AI 动作 = 类型化操作（nf-ai-action/1 · nf-action-journal/1 · nf-ai-doc/1）S1–S5 e2e（真 core + CLI + schema/fixtures + 三面 + Studio 静态；MCP 见 desktop 测试）。

覆盖 14 道：
1 schema/fixtures/registry/docs/error codes/生成物新鲜度；2 已注册 kind 白名单（5）+ append-text/未知 kind 拒（NF-ACT-002 零写）；
3 slot-edit / block-rewrite / suggestion-insert / query / validate 各 kind 真跑；4 preview 只写 journal 不写 target（before/after/diff/affected/digests）；
5 preview/apply 门槛：缺 confirm→NF-ACT-030、stale→NF-ACT-020、非 previewed/stale 状态→NF-ACT-005、reject 无 reason→NF-ACT-031；
6 apply 改真实 target 并 digest 一致（after=result=live；契约重算；journal 追加）；7 undo 回 before_digest / redo 回 after_digest / 顺序与幂等；
8 replay 从 journal 重建状态 digest 与执行/live 一致（to_seq、两次确定性、漂移报 NF-ACT-020）；9 session-undo 到初始/指定 seq（多动作/多目标、journal 只追加、already）；
10 query/validate 只读零写；11 journal 篡改/seq 断链/坏 JSON/快照 digest→NF-ACT-040/041/042，live 漂移→020（verify/replay 报告，读 op fail-closed）；
12 无直接写后门（AI 只经注册 op；append-text 不存在；provenance；append-only）；13 CLI/core 同 digest + consent/权限矩阵；14 性能 + Studio 静态/键盘/读屏/未跑声明 + 既有面回归。

运行：python -X utf8 -m pytest app/tests/test_v6_47_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures"
T_CARDS = "5e6d80bad15f47a9ec4a982d2e1e0d63f24a1d35cb93da8eebe4a114dccf0e14"
F_CARDS = "a8b0def1391df5e585f08128d863ccd5b2d7b0bbef75baed93db4e6a061a0718"
AT = "2026-12-18T02:30:00+08:00"
AT2 = "2026-12-18T02:35:00+08:00"
AT3 = "2026-12-18T02:40:00+08:00"
AT4 = "2026-12-18T02:45:00+08:00"
DOC_REL = "drafts/doc.json"
GENESIS = "0" * 64
ACTOR = {"agent": "agent:pytest", "model": "model-a", "provider": "acme"}
DOC = {
    "schema": "nf-ai-doc/1",
    "title": "V6-47 working document",
    "slots": [{"id": "SLT-01", "text": "Old slot one."}, {"id": "SLT-02", "text": "Old slot two."}],
    "blocks": [{"id": "b_01", "text": "Old paragraph one."}, {"id": "b_02", "text": "Old paragraph two."}],
    "suggestions": [],
}

READ_OPS = ["action-kinds", "action-show", "action-journal", "action-sessions", "action-replay", "action-verify"]
CHAIN_OPS = ["action-chain-list", "action-chain-show", "action-chain-verify"]
WRITE_OPS = ["action-preview", "action-apply", "action-undo", "action-redo", "action-reject", "action-session-undo"]
CHAIN_OPS += ["action-chain-resume", "action-chain-step"]
ACTION_SCHEMAS = ["nf-ai-doc", "nf-ai-action", "nf-action-journal", "nf-action-kinds", "nf-action-session-list",
                  "nf-action-replay", "nf-action-verify", "nf-action-operation"]


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[(list(e.absolute_path), e.message) for e in errs][:5]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _fresh(tmp_path: Path, name: str = "root", doc=None, rel: str = DOC_REL) -> Path:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    d = DOC if doc is None else doc
    t = root / rel
    t.parent.mkdir(parents=True, exist_ok=True)
    t.write_bytes(_canon(d))
    return root


def _live(root: Path, rel: str = DOC_REL) -> dict:
    return json.loads((root / rel).read_text(encoding="utf-8"))


def _live_digest(root: Path, rel: str = DOC_REL) -> str:
    return _digest(_live(root, rel))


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


def _cli_ok(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] == 0 and env["ok"] is True, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), env
    assert env["error"].get("code") and env["error"].get("message") and env["error"].get("fix"), env
    return env


def _preview(core: Path, root: Path, kind: str, args: dict, **over) -> dict:
    req = {"root": str(root), "kind": kind, "target": DOC_REL, "args": args, "actor": ACTOR, "at": AT, "by": "pytest"}
    req.update(over)
    return _ok(core, "action-preview", req)


def _apply(core: Path, root: Path, aid: str, **over) -> dict:
    req = {"root": str(root), "action_id": aid, "confirm": True, "by": "pytest", "at": AT2}
    req.update(over)
    return _ok(core, "action-apply", req)


def _journal(core: Path, root: Path, sid: str) -> dict:
    return _ok(core, "action-journal", {"root": str(root), "session_id": sid})


def _replay(core: Path, root: Path, sid: str, **over) -> dict:
    req = {"root": str(root), "session_id": sid}
    req.update(over)
    return _ok(core, "action-replay", req)


def _entry_digest(entry: dict) -> str:
    return _digest({k: v for k, v in entry.items() if k != "entry_digest"})


def _journal_digest(j: dict) -> str:
    return _digest({k: v for k, v in j.items() if k not in ("journal_digest", "updated_at")})


def _rechain(j: dict) -> dict:
    """测试用：把临时改过的 journal 重新算链（模拟能重算全链的恶意者）→ 验证内容自洽检查仍能抓到快照 digest 不符。"""
    j = copy.deepcopy(j)
    prev = GENESIS
    for e in j["entries"]:
        e["prev_digest"] = prev
        e["entry_digest"] = _entry_digest(e)
        prev = e["entry_digest"]
    j["head_digest"] = prev
    j["journal_digest"] = _journal_digest(j)
    return j


def _write_journal(root: Path, sid: str, j: dict) -> Path:
    p = root / "agent-sessions" / sid / "journal.json"
    p.write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
    return p


# ---------------------------------------------------------------- q1

def test_q01_schema_fixtures_registry_docs_and_error_codes():
    stems = sorted(p.name[:-len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383, len(stems)
    for name in ACTION_SCHEMAS:
        assert name in stems
        jsonschema.Draft202012Validator.check_schema(_schema(name))
        assert list((FIX / "schema" / "valid" / name).glob("*.json")), f"{name} 缺正样例"
        assert len(list((FIX / "schema" / "invalid" / name).glob("*.json"))) >= 2, f"{name} 反样例少于 2"
    exp = _load_expected()
    codes = {c["code"] for c in _load_errors()["codes"]}
    for k, v in exp.items():
        if v["schema"] in ACTION_SCHEMAS:
            assert all(c in codes for c in v["codes"]), (k, v["codes"])
    for c in _load_errors()["codes"]:
        if c["code"].startswith("NF-ACT-"):
            assert c["message"] and c["fix"] and c["exit"] in (1, 2, 3), c
    for i in [1, 2, 3, 4, 5, 6, 20, 30, 31, 32, 40, 41, 42]:
        assert f"NF-ACT-{i:03d}" in codes, f"NF-ACT-{i:03d} 未登记"
    # 生成物新鲜度
    for script, args in [
        ("scripts/nf_tools.py", ["--check"]),
        ("scripts/nf_capabilities.py", ["--check"]),
        ("app/cli/tools/gen_fixtures.py", ["--check"]),
        ("scripts/agent_tools.py", ["--check"]),
        ("app/scripts/app_ops.py", ["--check"]),
    ]:
        p = subprocess.run(["python", "-X", "utf8", str(REPO / script), *args], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, script + "\n" + p.stdout[-800:] + p.stderr[-800:]
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    assert len(reg["entries"]) == 868
    for op in READ_OPS:
        e = by[op]
        assert e["annotations"]["readOnlyHint"] is True and e["annotations"]["idempotentHint"] is True, op
        assert e["consent_required"] is False and e["capability"] is None and e["side_effect"] == "none", op
    for op in WRITE_OPS:
        e = by[op]
        assert e["annotations"]["readOnlyHint"] is False and e["consent_required"] is True, op
        assert e["capability"] == "edit" and e["side_effect"] == "fs_write", op
        assert e["examples"] and any(x.get("output") for x in e["examples"]), f"{op} 缺实跑 golden"
        for ex in e["examples"]:
            jsonschema.Draft202012Validator(e["input_schema"]).validate(ex["input"])
            jsonschema.Draft202012Validator(e["output_schema"]).validate(ex["output"])
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    for op in WRITE_OPS:
        assert caps.get(op) == "edit"
    for op in READ_OPS:
        assert caps.get(op) is None
    tools = {o["name"]: o for o in json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]}
    for op in READ_OPS + WRITE_OPS:
        assert op in tools
    assert tools["action-preview"]["side_effect"] == "fs_write" and tools["action-replay"]["side_effect"] == "none"
    assert not any("append-text" in name for name in tools), "不应存在 append-text 工具"
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    for op in READ_OPS + WRITE_OPS:
        assert ("| \x60" + op + "\x60 |") in cli_doc, op
    assert "## 43. \x60nf action\x60 子命令（V6-47 AI 动作 = 类型化操作" in cli_doc
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "nf-ai-action/1" in contract and "nf-action-journal/1" in contract
    assert "5.57 V6-47 AI 动作 = 类型化操作" in contract
    doc_fix = json.loads((FIX / "ai-actions" / "doc.json").read_text(encoding="utf-8"))
    _js("nf-ai-doc", doc_fix)
    assert _digest(doc_fix) == _digest(DOC) or doc_fix["schema"] == "nf-ai-doc/1"


def _load_expected() -> dict:
    return json.loads((FIX / "schema" / "invalid" / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]


def _load_errors() -> dict:
    return json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- q2

def test_q02_registered_whitelist_and_no_append_text_backdoor(core, tmp_path):
    kinds = _ok(core, "action-kinds", {})
    _js("nf-action-kinds", kinds)
    assert kinds["count"] == 5
    assert [k["kind"] for k in kinds["kinds"]] == ["slot-edit", "block-rewrite", "suggestion-insert", "query", "validate"]
    byk = {k["kind"]: k for k in kinds["kinds"]}
    assert [k for k in byk if byk[k]["mutating"]] == ["slot-edit", "block-rewrite", "suggestion-insert"]
    assert byk["slot-edit"]["required_args"] == ["slot", "text"] and byk["slot-edit"]["target_schema"] == "nf-ai-doc/1"
    assert byk["suggestion-insert"]["optional_args"] == ["rationale"]
    assert kinds["kinds_digest"] == _digest(kinds["kinds"])

    root = _fresh(tmp_path)
    before = _tree(root)
    # append-text 后门：未注册 kind → NF-ACT-002 exit 2 零写（不建 agent-sessions）
    for bad_kind in ("append-text", "append_text", "write-text", "slot-append", "free-write"):
        env = _fail(core, "action-preview", {"root": str(root), "kind": bad_kind, "target": DOC_REL,
                                             "args": {"text": "一段直接追加的字"}, "actor": ACTOR, "at": AT}, "NF-ACT-002")
        assert env["exit"] == 2
    # 空 kind 先按请求非法（NF-ACT-001）；缺 kind 同理
    _fail(core, "action-preview", {"root": str(root), "kind": "", "target": DOC_REL,
                                    "args": {"text": "x"}, "actor": ACTOR, "at": AT}, "NF-ACT-001")
    # 缺 kind / 缺 target / 缺 args / 缺 actor / 坏 target 路径
    for req, code in [
        ({"root": str(root), "target": DOC_REL, "args": {}, "actor": ACTOR}, "NF-ACT-001"),
        ({"root": str(root), "kind": "slot-edit", "args": {"slot": "SLT-01", "text": "x"}, "actor": ACTOR}, "NF-ACT-001"),
        ({"root": str(root), "kind": "slot-edit", "target": DOC_REL, "actor": ACTOR}, "NF-ACT-001"),
        ({"root": str(root), "kind": "slot-edit", "target": DOC_REL, "args": {"slot": "SLT-01", "text": "x"}}, "NF-ACT-001"),
        ({"root": str(root), "kind": "slot-edit", "target": "../escape.json", "args": {"slot": "SLT-01", "text": "x"}, "actor": ACTOR}, "NF-ACT-001"),
        ({"root": str(root), "kind": "slot-edit", "target": "agent-sessions/x.json", "args": {"slot": "SLT-01", "text": "x"}, "actor": ACTOR}, "NF-ACT-001"),
        ({"root": str(root), "kind": "slot-edit", "target": "drafts/nope.json", "args": {"slot": "SLT-01", "text": "x"}, "actor": ACTOR}, "NF-ACT-003"),
        ({"root": str(root), "kind": "slot-edit", "target": DOC_REL, "args": {"slot": "SLT-01", "text": "x"}, "actor": {"agent": "  "}}, "NF-ACT-001"),
        ({"root": str(root), "kind": "slot-edit", "target": DOC_REL, "args": {"slot": "SLT-01", "text": "x", "extra": 1}, "actor": ACTOR}, "NF-ACT-006"),
        ({"root": str(root), "kind": "slot-edit", "target": DOC_REL, "args": {"slot": "SLT-99", "text": "x"}, "actor": ACTOR}, "NF-ACT-006"),
        ({"root": str(root), "kind": "slot-edit", "target": DOC_REL, "args": {"slot": "SLT-01", "text": "Old slot one."}, "actor": ACTOR}, "NF-ACT-006"),
        ({"root": str(root), "kind": "block-rewrite", "target": DOC_REL, "args": {"block_id": "nope", "text": "x"}, "actor": ACTOR}, "NF-ACT-006"),
        ({"root": str(root), "kind": "suggestion-insert", "target": DOC_REL, "args": {"block_id": "b_01", "text": "x"}, "actor": "agent:str"}, "NF-ACT-001"),
    ]:
        _fail(core, "action-preview", req, code)
    assert _tree(root) == before, "被拒请求必须零写（连 agent-sessions/ 都不创建）"
    assert not (root / "agent-sessions").exists()
    # 注册表/工具面也没有 append-text 后门
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    for e in reg["entries"]:
        assert "append-text" not in e["name"]
    # 无 append-text 的 action-* op
    action_ops = sorted(e["name"] for e in reg["entries"] if e["name"].startswith("action-"))
    assert action_ops == sorted(READ_OPS + WRITE_OPS + CHAIN_OPS)


# ---------------------------------------------------------------- q3

def test_q03_all_five_kinds_work_on_real_doc(core, tmp_path):
    root = _fresh(tmp_path)
    orig = _live_digest(root)

    # slot-edit
    p1 = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "New slot one."})
    assert p1["status"] == "previewed" and p1["seq"] == 1
    a1 = _apply(core, root, p1["action_id"])
    assert a1["status"] == "applied" and _live(root)["slots"][0]["text"] == "New slot one."
    # 当场重放同一 apply：target 仍 == after_digest → already=true（幂等，不追加事件）
    a1_again = _apply(core, root, p1["action_id"])
    assert a1_again["already"] is True and a1_again["result_digest"] == a1["result_digest"]
    assert _live(root)["slots"][1]["text"] == "Old slot two."
    af = p1["preview"]["affected"]
    assert len(af) == 1 and af[0]["kind"] == "slot" and af[0]["id"] == "SLT-01" and af[0]["op"] == "edit"
    assert af[0]["path"] == "$.slots[0].text"
    assert af[0]["before_digest"] == _sha_bytes(b"Old slot one.") and af[0]["after_digest"] == _sha_bytes(b"New slot one.")

    # block-rewrite
    p2 = _preview(core, root, "block-rewrite", {"block_id": "b_02", "text": "New paragraph two."}, session_id=p1["session_id"])
    assert p2["preview"]["affected"][0]["kind"] == "block" and p2["preview"]["affected"][0]["op"] == "rewrite"
    a2 = _apply(core, root, p2["action_id"])
    assert a2["status"] == "applied" and _live(root)["blocks"][1]["text"] == "New paragraph two."
    assert _live(root)["blocks"][0]["text"] == "Old paragraph one."

    # suggestion-insert（追加 suggestions，不改 blocks）
    blocks_before = copy.deepcopy(_live(root)["blocks"])
    p3 = _preview(core, root, "suggestion-insert", {"block_id": "b_01", "text": "Tighten the opening.", "rationale": "concise"}, session_id=p1["session_id"])
    assert p3["preview"]["affected"][0]["kind"] == "suggestion" and p3["preview"]["affected"][0]["op"] == "insert"
    a3 = _apply(core, root, p3["action_id"])
    live = _live(root)
    assert live["blocks"] == blocks_before
    assert len(live["suggestions"]) == 1
    sg = live["suggestions"][0]
    assert sg["block_id"] == "b_01" and sg["text"] == "Tighten the opening." and sg["rationale"] == "concise"
    assert sg["status"] == "open" and sg["created_at"] == AT and sg["action_id"] == p3["action_id"]
    assert sg["id"].startswith("sg_") and len(sg["id"]) == 19
    assert p3["preview"]["affected"][0]["id"] == sg["id"]

    # query 只读
    t0 = _tree(root)
    q = _preview(core, root, "query", {"query": "New paragraph"})
    assert q["read_only"] is True and q["journaled"] is False and q["session_id"] is None and q["seq"] is None
    assert q["status"] == "applied" and q["result"]["count"] == 1 and q["result"]["hits"][0]["id"] == "b_02"
    assert q["result_digest"] == _digest(q["result"])
    assert _tree(root) == t0

    # validate 只读
    v = _preview(core, root, "validate", {"required_terms": ["New slot one", "Tighten"], "forbid_terms": ["Old slot one"], "min_slots": 2, "min_blocks": 2})
    assert v["read_only"] is True and v["journaled"] is False
    assert v["result"]["valid"] is True and v["result"]["issues"] == []
    # chars = slots + blocks 文本字符数（建议文本不计入）
    assert v["result"]["summary"] == {"slots": 2, "blocks": 2, "suggestions": 1, "chars": 62}
    assert _tree(root) == t0

    # 三个 mutating 动作都进了 journal（3 preview + 3 apply = 6 entries）
    j = _journal(core, root, p1["session_id"])
    assert len(j["entries"]) == 6
    assert [e["event"] for e in j["entries"]] == ["preview", "apply", "preview", "apply", "preview", "apply"]
    for e in j["entries"]:
        _js("nf-action-journal", j)
        assert e["entry_digest"] == _entry_digest(e)
    assert j["head_digest"] == j["entries"][-1]["entry_digest"]
    assert j["journal_digest"] == _journal_digest(j)

    # 幂等：同 preview 重放 already=true 不追加事件；a1 之后 target 已前进，再 apply a1 → NF-ACT-020 stale 零写
    p1b = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "New slot one."})
    assert p1b["already"] is True and p1b["action_id"] == p1["action_id"]
    _fail(core, "action-apply", {"root": str(root), "action_id": p1["action_id"], "confirm": True, "at": AT2}, "NF-ACT-020")
    assert len(_journal(core, root, p1["session_id"])["entries"]) == 6
    # 最终 live digest == 最后一次 apply 的 result_digest
    assert _live_digest(root) == a3["result_digest"] != orig


# ---------------------------------------------------------------- q4

def test_q04_preview_writes_only_journal_not_target(core, tmp_path):
    root = _fresh(tmp_path)
    orig_bytes = (root / DOC_REL).read_bytes()
    before = _tree(root)
    p = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "Previewed new text."}, goal="preview-only session")
    after = _tree(root)
    sid = p["session_id"]
    new_files = sorted(set(after) - set(before))
    assert new_files == [f"agent-sessions/{sid}/journal.json"], new_files
    assert (root / DOC_REL).read_bytes() == orig_bytes, "preview 不得改 target 字节"
    _js("nf-ai-action", p)
    assert p["status"] == "previewed" and p["journaled"] is True and p["read_only"] is False
    assert p["action_id"].startswith("aa_") and len(p["action_id"]) == 19
    assert sid.startswith("as_") and len(sid) == 19
    pv = p["preview"]
    assert pv["before_digest"] == _digest(DOC)
    assert pv["after_digest"] != pv["before_digest"]
    assert pv["changed"] is True and len(pv["affected"]) == 1
    assert pv["diff"]["algorithm"] == "myers" and pv["diff"]["changed"] is True
    assert pv["diff"]["before_digest"] == pv["before_digest"] and pv["diff"]["after_digest"] == pv["after_digest"]
    assert len(pv["diff"]["hunks"]) >= 1 and sum(pv["diff"]["stats"].values()) > 0
    assert pv["before_text"] and pv["after_text"] and pv["summary"]
    assert _digest(json.loads(pv["before_text"])) == pv["before_digest"]
    assert _digest(json.loads(pv["after_text"])) == pv["after_digest"]
    assert pv["after_text"] != pv["before_text"]
    # journal：只追加 1 条 preview 事件，payload 带完整 action + 快照
    j = _journal(core, root, sid)
    _js("nf-action-journal", j)
    assert len(j["entries"]) == 1
    e = j["entries"][0]
    assert e["seq"] == 1 and e["event"] == "preview" and e["action_id"] == p["action_id"]
    assert e["prev_digest"] == GENESIS
    assert e["payload"]["action"]["action_id"] == p["action_id"]
    assert e["payload"]["action"]["status"] == "previewed"
    assert e["entry_digest"] == _entry_digest(e)
    assert j["head_digest"] == e["entry_digest"] and j["journal_digest"] == _journal_digest(j)
    assert j["goal"] == "preview-only session"
    # replay 只读：preview-only 会话状态=初始（preview 不改状态），live 一致 → ok
    rp = _replay(core, root, sid)
    _js("nf-action-replay", rp)
    assert rp["ok"] is True and rp["total_seq"] == 1
    assert rp["steps"][0]["state_digest"] == pv["before_digest"]
    assert rp["states"][0]["replayed_digest"] == pv["before_digest"] == rp["states"][0]["live_digest"]
    assert rp["states"][0]["matches_live"] is True and rp["states"][0]["matches_journal"] is True
    # action-show 只读同数据
    sh = _ok(core, "action-show", {"root": str(root), "action_id": p["action_id"]})
    _js("nf-ai-action", sh)
    assert sh["status"] == "previewed" and sh["preview"]["after_digest"] == pv["after_digest"]
    sh2 = _ok(core, "action-show", {"root": str(root), "session_id": sid, "seq": 1})
    assert sh2["action_id"] == p["action_id"]
    # 只读 op 不改盘
    t0 = _tree(root)
    _ok(core, "action-sessions", {"root": str(root)})
    _ok(core, "action-verify", {"root": str(root)})
    assert _tree(root) == t0
    # preview 后不 apply：target 原样
    assert (root / DOC_REL).read_bytes() == orig_bytes


# ---------------------------------------------------------------- q5

def test_q05_apply_gates_confirm_stale_status_and_reject(core, tmp_path):
    root = _fresh(tmp_path)
    orig = _live_digest(root)
    p = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "Gated edit."})
    aid = p["action_id"]
    t0 = _tree(root)
    # 缺 confirm → NF-ACT-030 exit 3 零写
    env = _fail(core, "action-apply", {"root": str(root), "action_id": aid, "at": AT2}, "NF-ACT-030")
    assert env["exit"] == 3
    env = _fail(core, "action-apply", {"root": str(root), "action_id": aid, "confirm": False, "at": AT2}, "NF-ACT-030")
    assert env["exit"] == 3
    assert _tree(root) == t0 and _live_digest(root) == orig
    # previewed 不能 undo / redo
    _fail(core, "action-undo", {"root": str(root), "action_id": aid, "confirm": True, "at": AT2}, "NF-ACT-005")
    _fail(core, "action-redo", {"root": str(root), "action_id": aid, "confirm": True, "at": AT2}, "NF-ACT-005")
    # reject 空 reason → NF-ACT-031 exit 3 零写；被拒后 status 仍 previewed
    env = _fail(core, "action-reject", {"root": str(root), "action_id": aid, "reason": "  ", "at": AT2}, "NF-ACT-031")
    assert env["exit"] == 3
    assert _tree(root) == t0
    rj = _ok(core, "action-reject", {"root": str(root), "action_id": aid, "reason": "not wanted", "by": "pytest", "at": AT2})
    _js("nf-ai-action", rj)
    assert rj["status"] == "rejected" and rj["rejection_reason"] == "not wanted" and rj["rejected_at"] == AT2
    assert _live_digest(root) == orig
    assert len(_journal(core, root, p["session_id"])["entries"]) == 2
    # rejected 不能再 apply / reject 幂等 / undo 不接
    _fail(core, "action-apply", {"root": str(root), "action_id": aid, "confirm": True, "at": AT2}, "NF-ACT-005")
    rj2 = _ok(core, "action-reject", {"root": str(root), "action_id": aid, "reason": "again", "at": AT2})
    assert rj2["already"] is True and len(_journal(core, root, p["session_id"])["entries"]) == 2
    _fail(core, "action-undo", {"root": str(root), "action_id": aid, "confirm": True, "at": AT2}, "NF-ACT-005")

    # stale：preview 后外部改 target → apply NF-ACT-020 exit 3 零写
    root2 = _fresh(tmp_path, "root2")
    p2 = _preview(core, root2, "slot-edit", {"slot": "SLT-01", "text": "Stale edit."})
    live = _live(root2)
    live["slots"][0]["text"] = "Out-of-band edit."
    (root2 / DOC_REL).write_bytes(_canon(live))
    stale_bytes = (root2 / DOC_REL).read_bytes()
    env = _fail(core, "action-apply", {"root": str(root2), "action_id": p2["action_id"], "confirm": True, "at": AT2}, "NF-ACT-020")
    assert env["exit"] == 3
    assert (root2 / DOC_REL).read_bytes() == stale_bytes, "stale apply 零写"
    assert _ok(core, "action-show", {"root": str(root2), "action_id": p2["action_id"]})["status"] == "previewed"
    # 过期 preview 不能 undo
    _fail(core, "action-undo", {"root": str(root2), "action_id": p2["action_id"], "confirm": True, "at": AT2}, "NF-ACT-005")

    # 契约复核：preview 后把 args 改掉（需要重算链）→ apply 必须 NF-ACT-020，不改 target
    root3 = _fresh(tmp_path, "root3")
    p3 = _preview(core, root3, "slot-edit", {"slot": "SLT-01", "text": "Contract edit."})
    j = _journal(core, root3, p3["session_id"])
    j["entries"][0]["payload"]["action"]["args"]["text"] = "Tampered args text."
    j = _rechain(j)
    _write_journal(root3, p3["session_id"], j)
    before3 = (root3 / DOC_REL).read_bytes()
    _fail(core, "action-apply", {"root": str(root3), "action_id": p3["action_id"], "confirm": True, "at": AT2}, "NF-ACT-020")
    assert (root3 / DOC_REL).read_bytes() == before3

    # 非 previewed 状态：dup apply / undone → 005 或 already
    root4 = _fresh(tmp_path, "root4")
    p4 = _preview(core, root4, "slot-edit", {"slot": "SLT-01", "text": "Applied once."})
    a4 = _apply(core, root4, p4["action_id"])
    assert a4["status"] == "applied"
    _fail(core, "action-reject", {"root": str(root4), "action_id": p4["action_id"], "reason": "late", "at": AT2}, "NF-ACT-005")
    a4b = _apply(core, root4, p4["action_id"])
    assert a4b["already"] is True
    _fail(core, "action-apply", {"root": str(root4), "action_id": "aa_" + "0" * 16, "confirm": True, "at": AT2}, "NF-ACT-004")


# ---------------------------------------------------------------- q6

def test_q06_apply_changes_real_state_and_digests_consistent(core, tmp_path):
    root = _fresh(tmp_path)
    orig = _live_digest(root)
    p = _preview(core, root, "block-rewrite", {"block_id": "b_01", "text": "Applied real paragraph one."})
    aid = p["action_id"]; sid = p["session_id"]
    a = _apply(core, root, aid, by="applier", at=AT2)
    _js("nf-ai-action", a)
    assert a["status"] == "applied" and a["already"] is False
    assert a["result_digest"] == a["preview"]["after_digest"] == p["preview"]["after_digest"]
    assert a["applied_at"] == AT2 and a["applied_by"] == "applier" and a["undone_at"] is None
    assert a["redo_count"] == 0
    assert [e["event"] for e in a["events"]] == ["preview", "apply"]
    assert [e["seq"] for e in a["events"]] == [1, 2]
    live = _live(root)
    assert live["blocks"][0]["text"] == "Applied real paragraph one." and live["blocks"][1]["text"] == "Old paragraph two."
    assert _live_digest(root) == a["result_digest"] == a["preview"]["after_digest"]
    assert _live_digest(root) != orig
    # target 字节 == canonical(after_text)
    assert (root / DOC_REL).read_bytes() == a["preview"]["after_text"].encode("utf-8")
    # journal：2 entries，prev 链，digest 复算
    j = _journal(core, root, sid)
    _js("nf-action-journal", j)
    assert len(j["entries"]) == 2
    assert j["entries"][0]["prev_digest"] == GENESIS
    assert j["entries"][1]["prev_digest"] == j["entries"][0]["entry_digest"]
    for i, e in enumerate(j["entries"]):
        assert e["seq"] == i + 1 and e["entry_digest"] == _entry_digest(e)
        assert e["at"] == (AT if i == 0 else AT2)
    assert j["head_digest"] == j["entries"][-1]["entry_digest"] and j["journal_digest"] == _journal_digest(j)
    ap_ev = j["entries"][1]["payload"]
    assert ap_ev["before_digest"] == orig and ap_ev["after_digest"] == a["result_digest"]
    assert ap_ev["result_digest"] == a["result_digest"] and ap_ev["target_path"] == DOC_REL
    # 修改后的文档仍合 nf-ai-doc schema
    _js("nf-ai-doc", live)
    # show 一致
    sh = _ok(core, "action-show", {"root": str(root), "action_id": aid})
    assert sh["status"] == "applied" and sh["result_digest"] == a["result_digest"]
    assert len(sh["events"]) == 2
    # 另一个 preview 在 apply 后基于旧 before_digest → stale 020 零写
    root2 = _fresh(tmp_path, "root2")
    pa = _preview(core, root2, "slot-edit", {"slot": "SLT-01", "text": "First."})
    pb = _preview(core, root2, "slot-edit", {"slot": "SLT-02", "text": "Second."})
    _apply(core, root2, pa["action_id"])
    before_bytes = (root2 / DOC_REL).read_bytes()
    _fail(core, "action-apply", {"root": str(root2), "action_id": pb["action_id"], "confirm": True, "at": AT2}, "NF-ACT-020")
    assert (root2 / DOC_REL).read_bytes() == before_bytes
    # verify 通过
    vf = _ok(core, "action-verify", {"root": str(root)})
    _js("nf-action-verify", vf)
    assert vf["ok"] is True and vf["checked_sessions"] == 1 and vf["checked_entries"] == 2
    assert vf["verify_digest"] == _digest({k: v for k, v in vf.items() if k != "verify_digest"})


# ---------------------------------------------------------------- q7

def test_q07_undo_redo_order_idempotency_and_stale(core, tmp_path):
    root = _fresh(tmp_path)
    orig = _live_digest(root)
    p1 = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "First edit."})
    a1 = _apply(core, root, p1["action_id"], at=AT2)
    d1 = a1["result_digest"]
    p2 = _preview(core, root, "block-rewrite", {"block_id": "b_02", "text": "Second edit."}, session_id=p1["session_id"], at=AT2)
    a2 = _apply(core, root, p2["action_id"], at=AT3)
    d2 = a2["result_digest"]
    sid = p1["session_id"]
    assert _live_digest(root) == d2

    # 缺 confirm → NF-ACT-030 零写
    env = _fail(core, "action-undo", {"root": str(root), "action_id": p2["action_id"], "at": AT3}, "NF-ACT-030")
    assert env["exit"] == 3
    assert _live_digest(root) == d2
    # 同 target 必须先撤更晚的 a2
    _fail(core, "action-undo", {"root": str(root), "action_id": p1["action_id"], "confirm": True, "at": AT3}, "NF-ACT-005")
    assert _live_digest(root) == d2

    # undo a2 → 回到 d1
    u2 = _ok(core, "action-undo", {"root": str(root), "action_id": p2["action_id"], "confirm": True, "by": "undoer", "at": AT3})
    _js("nf-ai-action", u2)
    assert u2["status"] == "undone" and u2["result_digest"] is None
    assert u2["undone_at"] == AT3 and u2["undone_by"] == "undoer"
    assert _live_digest(root) == d1 == p2["preview"]["before_digest"]
    assert [e["event"] for e in u2["events"]] == ["preview", "apply", "undo"]
    # 幂等 again
    u2b = _ok(core, "action-undo", {"root": str(root), "action_id": p2["action_id"], "confirm": True, "at": AT3})
    assert u2b["already"] is True and len(_journal(core, root, sid)["entries"]) == 5
    # undo a1 → 回到初始 orig
    u1 = _ok(core, "action-undo", {"root": str(root), "action_id": p1["action_id"], "confirm": True, "at": AT3})
    assert u1["status"] == "undone" and _live_digest(root) == orig == p1["preview"]["before_digest"]
    assert (root / DOC_REL).read_bytes() == _canon(DOC)
    # 对已 undone 且 live==before 的再次 undo → 幂等 already=true
    u1b = _ok(core, "action-undo", {"root": str(root), "action_id": p1["action_id"], "confirm": True, "at": AT3})
    assert u1b["already"] is True

    # redo a1 → d1
    r1 = _ok(core, "action-redo", {"root": str(root), "action_id": p1["action_id"], "confirm": True, "at": AT4})
    _js("nf-ai-action", r1)
    assert r1["status"] == "applied" and r1["redo_count"] == 1 and r1["result_digest"] == d1
    assert _live_digest(root) == d1
    assert [e["event"] for e in r1["events"]] == ["preview", "apply", "undo", "redo"]
    # redo a2 → d2
    r2 = _ok(core, "action-redo", {"root": str(root), "action_id": p2["action_id"], "confirm": True, "at": AT4})
    assert r2["status"] == "applied" and r2["redo_count"] == 1 and _live_digest(root) == d2
    # redo applied → already
    r2b = _ok(core, "action-redo", {"root": str(root), "action_id": p2["action_id"], "confirm": True, "at": AT4})
    assert r2b["already"] is True
    # journal 追加计数：2 preview + 2 apply + 2 undo + 2 redo = 8（+ 幂等调用不追加）
    j = _journal(core, root, sid)
    assert len(j["entries"]) == 8
    assert [e["event"] for e in j["entries"]] == ["preview", "apply", "preview", "apply", "undo", "undo", "redo", "redo"]
    assert j["journal_digest"] == _journal_digest(j)
    vf = _ok(core, "action-verify", {"root": str(root)})
    assert vf["ok"] is True
    rp = _replay(core, root, sid)
    assert rp["ok"] is True and rp["states"][0]["replayed_digest"] == d2 == _live_digest(root)

    # 外部漂移：undo 必须 NF-ACT-020 零写；redo 也必须 NF-ACT-020
    live = _live(root)
    live["slots"][0]["text"] = "Drifted outside."
    (root / DOC_REL).write_bytes(_canon(live))
    drift_bytes = (root / DOC_REL).read_bytes()
    env = _fail(core, "action-undo", {"root": str(root), "action_id": p2["action_id"], "confirm": True, "at": AT4}, "NF-ACT-020")
    assert env["exit"] == 3
    assert (root / DOC_REL).read_bytes() == drift_bytes
    rp_bad = _replay(core, root, sid)
    assert rp_bad["ok"] is False and any(i["code"] == "NF-ACT-020" for i in rp_bad["issues"])
    vf_bad = _ok(core, "action-verify", {"root": str(root)})
    assert vf_bad["ok"] is False and any(i["code"] == "NF-ACT-020" for i in vf_bad["issues"])
    # 恢复 live 后又能通过
    restored_d2 = {**DOC, "slots": [{"id": "SLT-01", "text": "First edit."}, {"id": "SLT-02", "text": "Old slot two."}], "blocks": [{"id": "b_01", "text": "Old paragraph one."}, {"id": "b_02", "text": "Second edit."}], "suggestions": []}
    (root / DOC_REL).write_bytes(_canon(restored_d2))
    assert _live_digest(root) == d2
    assert _replay(core, root, sid)["ok"] is True


# ---------------------------------------------------------------- q8

def test_q08_replay_rebuilds_digest_matching_execution(core, tmp_path):
    root = _fresh(tmp_path)
    p1 = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "Replay edit one."})
    a1 = _apply(core, root, p1["action_id"], at=AT2)
    d1 = a1["result_digest"]; sid = p1["session_id"]
    p2 = _preview(core, root, "block-rewrite", {"block_id": "b_01", "text": "Replay edit two."}, session_id=sid, at=AT2)
    a2 = _apply(core, root, p2["action_id"], at=AT3)
    d2 = a2["result_digest"]
    _ok(core, "action-undo", {"root": str(root), "action_id": p2["action_id"], "confirm": True, "at": AT3})
    assert _live_digest(root) == d1
    r2 = _ok(core, "action-redo", {"root": str(root), "action_id": p2["action_id"], "confirm": True, "at": AT4})
    assert _live_digest(root) == d2 == r2["result_digest"]

    rp = _replay(core, root, sid)
    _js("nf-action-replay", rp)
    assert rp["ok"] is True and rp["to_seq"] == rp["total_seq"] == 6
    assert [s["event"] for s in rp["steps"]] == ["preview", "apply", "preview", "apply", "undo", "redo"]
    assert [s["seq"] for s in rp["steps"]] == [1, 2, 3, 4, 5, 6]
    assert rp["steps"][0]["state_digest"] == p1["preview"]["before_digest"]
    assert rp["steps"][1]["state_digest"] == d1
    assert rp["steps"][3]["state_digest"] == d2
    assert rp["steps"][4]["state_digest"] == d1
    assert rp["steps"][5]["state_digest"] == d2
    assert len(rp["states"]) == 1
    st = rp["states"][0]
    assert st["path"] == DOC_REL and st["replayed_digest"] == d2 == st["live_digest"]
    assert st["matches_live"] is True and st["matches_journal"] is True
    assert rp["replay_digest"] == _digest({k: v for k, v in rp.items() if k != "replay_digest"})
    # 两次 replay 逐字节相同的 replay_digest / steps
    rp_again = _replay(core, root, sid)
    assert rp_again["replay_digest"] == rp["replay_digest"] and rp_again == rp
    # 回放到历史 seq：重建摘要 = 当时的状态；live 已前进 → ok=false + NF-ACT-020（replayed 仍与 journal 一致）
    rp2 = _replay(core, root, sid, to_seq=2)
    assert rp2["ok"] is False and rp2["to_seq"] == 2 and len(rp2["steps"]) == 2
    assert rp2["states"][0]["replayed_digest"] == d1 and rp2["states"][0]["matches_journal"] is True
    assert rp2["states"][0]["matches_live"] is False
    assert any(i["code"] == "NF-ACT-020" for i in rp2["issues"])
    # 回放到 seq=4（a2 已 apply、尚未 undo）：状态 == d2 == 当前 live → ok
    rp4 = _replay(core, root, sid, to_seq=4)
    assert rp4["ok"] is True and rp4["states"][0]["replayed_digest"] == d2
    # to_seq=0：空回放；状态空 → ok，无 issue
    rp0 = _replay(core, root, sid, to_seq=0)
    assert rp0["ok"] is True and rp0["steps"] == [] and rp0["states"] == []
    # to_seq 越界 / 不存在会话
    _fail(core, "action-replay", {"root": str(root), "session_id": sid, "to_seq": 7}, "NF-ACT-001")
    _fail(core, "action-replay", {"root": str(root), "session_id": "as_" + "0" * 16}, "NF-ACT-004")
    # replay 只读：不改盘
    t0 = _tree(root)
    _replay(core, root, sid)
    assert _tree(root) == t0


# ---------------------------------------------------------------- q9

def test_q09_session_undo_to_initial_and_to_seq_append_only(core, tmp_path):
    root = _fresh(tmp_path)
    orig = _live_digest(root)
    p1 = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "Session edit one."})
    sid = p1["session_id"]
    a1 = _apply(core, root, p1["action_id"], at=AT2); d1 = a1["result_digest"]
    p2 = _preview(core, root, "block-rewrite", {"block_id": "b_02", "text": "Session edit two."}, session_id=sid, at=AT2)
    a2 = _apply(core, root, p2["action_id"], at=AT2)
    p3 = _preview(core, root, "suggestion-insert", {"block_id": "b_01", "text": "Session suggestion."}, session_id=sid, at=AT2)
    a3 = _apply(core, root, p3["action_id"], at=AT2)
    j0 = _journal(core, root, sid)
    assert len(j0["entries"]) == 6

    # 缺 confirm → NF-ACT-030 零写
    env = _fail(core, "action-session-undo", {"root": str(root), "session_id": sid, "to_seq": 0, "at": AT4}, "NF-ACT-030")
    assert env["exit"] == 3
    assert len(_journal(core, root, sid)["entries"]) == 6 and _live_digest(root) == a3["result_digest"]

    # 到 seq=2（a1 已 apply 之后）：撤 a3、a2（倒序），a1 保留
    su = _ok(core, "action-session-undo", {"root": str(root), "session_id": sid, "to_seq": 2, "confirm": True, "by": "undoer", "at": AT4})
    _js("nf-action-operation", su)
    assert su["action"] == "session-undo" and su["ok"] is True and su["changed"] is True and su["already"] is False
    assert su["to_seq"] == 2 and su["total_seq_before"] == 6 and su["total_seq_after"] == 8 and su["entries_appended"] == 2
    assert su["undone_action_ids"] == [p3["action_id"], p2["action_id"]], su["undone_action_ids"]
    assert su["restored_states"] == [{"path": DOC_REL, "digest": d1}]
    assert _live_digest(root) == d1 == a1["result_digest"]
    assert su["receipt_digest"] == _digest({k: v for k, v in su.items() if k != "receipt_digest"})
    assert su["head_digest"] and su["journal_digest"]
    # journal 只追加：旧 6 条逐字不变，新增 2 条 undo
    j1 = _journal(core, root, sid)
    assert j1["entries"][:6] == j0["entries"]
    assert [e["event"] for e in j1["entries"][6:]] == ["undo", "undo"]
    assert [e["action_id"] for e in j1["entries"][6:]] == [p3["action_id"], p2["action_id"]]
    assert j1["journal_digest"] == _journal_digest(j1)
    assert j1["journal_digest"] == su["journal_digest"]
    assert _ok(core, "action-show", {"root": str(root), "action_id": p1["action_id"]})["status"] == "applied"
    assert _ok(core, "action-show", {"root": str(root), "action_id": p2["action_id"]})["status"] == "undone"
    assert _ok(core, "action-show", {"root": str(root), "action_id": p3["action_id"]})["status"] == "undone"
    rp = _replay(core, root, sid)
    assert rp["ok"] is True and rp["total_seq"] == 8 and rp["steps"][-1]["state_digest"] == d1
    assert rp["states"][0]["replayed_digest"] == d1 == _live_digest(root)

    # 重复 to_seq=2 → already=true，不追加
    su_b = _ok(core, "action-session-undo", {"root": str(root), "session_id": sid, "to_seq": 2, "confirm": True, "at": AT4})
    assert su_b["already"] is True and su_b["changed"] is False and su_b["entries_appended"] == 0
    assert len(_journal(core, root, sid)["entries"]) == 8

    # 到 0（初始）：撤 a1，live == 初始 orig
    su2 = _ok(core, "action-session-undo", {"root": str(root), "session_id": sid, "to_seq": 0, "confirm": True, "at": AT4})
    assert su2["changed"] is True and su2["entries_appended"] == 1 and su2["undone_action_ids"] == [p1["action_id"]]
    assert su2["restored_states"] == [{"path": DOC_REL, "digest": orig}]
    assert _live_digest(root) == orig == _digest(DOC)
    assert (root / DOC_REL).read_bytes() == _canon(DOC)
    j2 = _journal(core, root, sid)
    assert len(j2["entries"]) == 9 and j2["entries"][:8] == j1["entries"]
    assert _replay(core, root, sid)["ok"] is True
    # 再 to_seq=0 → already，无写入
    su3 = _ok(core, "action-session-undo", {"root": str(root), "session_id": sid, "to_seq": 0, "confirm": True, "at": AT4})
    assert su3["already"] is True and su3["changed"] is False and su3["entries_appended"] == 0
    # 越界 to_seq
    _fail(core, "action-session-undo", {"root": str(root), "session_id": sid, "to_seq": 999, "confirm": True}, "NF-ACT-001")
    _fail(core, "action-session-undo", {"root": str(root), "session_id": "as_" + "0" * 16, "confirm": True}, "NF-ACT-004")

    # 漂移：新会话 apply 后外部改 target → session-undo NF-ACT-020 零写
    root2 = _fresh(tmp_path, "root2")
    q1 = _preview(core, root2, "slot-edit", {"slot": "SLT-01", "text": "Will drift."})
    _apply(core, root2, q1["action_id"], at=AT2)
    dq = _live_digest(root2)
    lv = _live(root2); lv["slots"][1]["text"] = "Drifted second slot."
    (root2 / DOC_REL).write_bytes(_canon(lv))
    drift_bytes = (root2 / DOC_REL).read_bytes()
    env = _fail(core, "action-session-undo", {"root": str(root2), "session_id": q1["session_id"], "to_seq": 0, "confirm": True, "at": AT4}, "NF-ACT-020")
    assert env["exit"] == 3
    assert (root2 / DOC_REL).read_bytes() == drift_bytes
    assert len(_journal(core, root2, q1["session_id"])["entries"]) == 2

    # 多目标同一会话：session-undo 0 把两个 target 都恢复到初始
    root3 = _fresh(tmp_path, "root3")
    doc2 = copy.deepcopy(DOC); doc2["title"] = "second doc"; doc2["slots"][0]["text"] = "Second doc slot."
    (root3 / "drafts" / "doc2.json").write_bytes(_canon(doc2))
    orig2 = _digest(doc2)
    pA = _preview(core, root3, "slot-edit", {"slot": "SLT-01", "text": "Doc1 changed."})
    _apply(core, root3, pA["action_id"], at=AT2)
    pB = _preview(core, root3, "block-rewrite", {"block_id": "b_01", "text": "Doc2 block changed."}, session_id=pA["session_id"], target="drafts/doc2.json", at=AT2)
    _apply(core, root3, pB["action_id"], at=AT2)
    assert _live_digest(root3) != orig and _live_digest(root3, "drafts/doc2.json") != orig2
    su_m = _ok(core, "action-session-undo", {"root": str(root3), "session_id": pA["session_id"], "to_seq": 0, "confirm": True, "at": AT4})
    assert su_m["entries_appended"] == 2 and len(su_m["undone_action_ids"]) == 2
    assert {s["path"] for s in su_m["restored_states"]} == {DOC_REL, "drafts/doc2.json"}
    assert _live_digest(root3) == orig and _live_digest(root3, "drafts/doc2.json") == orig2
    rp3 = _replay(core, root3, pA["session_id"])
    assert rp3["ok"] is True and all(s["matches_live"] for s in rp3["states"]) and len(rp3["states"]) == 2


# ---------------------------------------------------------------- q10

def test_q10_query_and_validate_are_read_only_zero_write(core, tmp_path):
    root = _fresh(tmp_path)
    before = _tree(root)
    orig = _live_digest(root)

    q = _preview(core, root, "query", {"query": "slot"})
    _js("nf-ai-action", q)
    assert q["read_only"] is True and q["journaled"] is False and q["session_id"] is None and q["seq"] is None
    assert q["status"] == "applied" and q["result_digest"] == _digest(q["result"])
    r = q["result"]
    assert r["query"] == "slot" and r["scope"] == "all" and r["case_sensitive"] is False and r["limit"] == 20
    assert r["total"] == 2 and r["count"] == 2 and r["truncated"] is False
    assert [h["id"] for h in r["hits"]] == ["SLT-01", "SLT-02"]
    assert all(h["kind"] == "slot" and h["path"].startswith("$.slots[") for h in r["hits"])
    assert q["preview"]["before_digest"] == q["preview"]["after_digest"] == orig
    assert q["preview"]["changed"] is False and q["preview"]["diff"] is None and q["preview"]["affected"] == []
    # scope / case_sensitive / limit
    q_case = _preview(core, root, "query", {"query": "SLOT", "scope": "slots", "case_sensitive": True})
    assert q_case["result"]["count"] == 0 and q_case["result"]["total"] == 0
    q_scope = _preview(core, root, "query", {"query": "slot", "scope": "blocks"})
    assert q_scope["result"]["count"] == 0
    q_lim = _preview(core, root, "query", {"query": "o", "limit": 1})
    assert q_lim["result"]["count"] == 1 and q_lim["result"]["truncated"] is True and q_lim["result"]["total"] > 1

    v = _preview(core, root, "validate", {})
    _js("nf-ai-action", v)
    assert v["read_only"] is True and v["journaled"] is False and v["status"] == "applied"
    assert v["result"]["valid"] is True and v["result"]["issues"] == []
    assert v["result"]["summary"]["slots"] == 2 and v["result"]["summary"]["blocks"] == 2 and v["result"]["summary"]["suggestions"] == 0
    assert v["result_digest"] == _digest(v["result"])
    assert v["preview"]["changed"] is False and v["preview"]["diff"] is None and v["preview"]["affected"] == []
    assert v["preview"]["before_digest"] == v["preview"]["after_digest"] == orig
    v_ok = _preview(core, root, "validate", {"required_terms": ["Old slot one", "Old paragraph one"], "min_slots": 2, "min_blocks": 2})
    assert v_ok["result"]["valid"] is True
    for args in ({"required_terms": ["NOPE-MISSING"]}, {"forbid_terms": ["Old"]}, {"min_slots": 5}, {"min_blocks": 9}):
        vv = _preview(core, root, "validate", args)
        assert vv["result"]["valid"] is False and len(vv["result"]["issues"]) >= 1, args
        for i in vv["result"]["issues"]:
            assert i["code"] and i["path"] and i["message"] and i["fix"], i
    # 全部只读 kind：零写（root 树不变，agent-sessions 都不存在）
    assert _tree(root) == before
    assert not (root / "agent-sessions").exists()
    # 参数非法 → NF-ACT-006
    _fail(core, "action-preview", {"root": str(root), "kind": "query", "target": DOC_REL, "args": {"query": "x", "bogus": 1}, "actor": ACTOR}, "NF-ACT-006")
    _fail(core, "action-preview", {"root": str(root), "kind": "query", "target": DOC_REL, "args": {}, "actor": ACTOR}, "NF-ACT-006")
    _fail(core, "action-preview", {"root": str(root), "kind": "query", "target": DOC_REL, "args": {"query": "x", "limit": 0}, "actor": ACTOR}, "NF-ACT-006")
    _fail(core, "action-preview", {"root": str(root), "kind": "validate", "target": DOC_REL, "args": {"min_slots": -1}, "actor": ACTOR}, "NF-ACT-006")
    _fail(core, "action-preview", {"root": str(root), "kind": "validate", "target": DOC_REL, "args": {"required_terms": "x"}, "actor": ACTOR}, "NF-ACT-006")
    assert _tree(root) == before

    # 坏 schema doc：query → NF-ACT-003 拒；validate → valid=false 报告（issues 带 NF-ACT-003），仍零写
    bad_root = tmp_path / "bad-root"; (bad_root / "drafts").mkdir(parents=True)
    bad_doc = {"schema": "nf-ai-doc/1", "title": "missing blocks", "slots": [{"id": "SLT-01", "text": "x"}], "suggestions": []}
    (bad_root / DOC_REL).write_bytes(_canon(bad_doc))
    t_bad = _tree(bad_root)
    _fail(core, "action-preview", {"root": str(bad_root), "kind": "query", "target": DOC_REL, "args": {"query": "x"}, "actor": ACTOR}, "NF-ACT-003")
    vb = _preview(core, bad_root, "validate", {})
    assert vb["result"]["valid"] is False and any(i["code"] == "NF-ACT-003" for i in vb["result"]["issues"])
    assert _tree(bad_root) == t_bad and not (bad_root / "agent-sessions").exists()

    # 引用坏 block 的 suggestion：schema 过但 validate 报 issue（只读）
    ref_root = tmp_path / "ref-root"; (ref_root / "drafts").mkdir(parents=True)
    ref_doc = copy.deepcopy(DOC)
    ref_doc["suggestions"] = [{"id": "sg_0123456789abcdef", "block_id": "nope_missing", "text": "x", "rationale": None, "status": "open", "created_at": AT, "action_id": "aa_0123456789abcdef"}]
    (ref_root / DOC_REL).write_bytes(_canon(ref_doc))
    vr = _preview(core, ref_root, "validate", {})
    assert vr["result"]["valid"] is False and any(i["path"] == "$.suggestions[0].block_id" for i in vr["result"]["issues"])


# ---------------------------------------------------------------- q11

def test_q11_tamper_seq_break_snapshot_and_drift_detection(core, tmp_path):
    root = _fresh(tmp_path)
    p1 = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "Tamper base one."}, at=AT)
    sid = p1["session_id"]
    _apply(core, root, p1["action_id"], at=AT2)
    p2 = _preview(core, root, "block-rewrite", {"block_id": "b_01", "text": "Tamper base two."}, session_id=sid, at=AT2)
    _apply(core, root, p2["action_id"], at=AT2)
    jp = root / "agent-sessions" / sid / "journal.json"
    orig_j = copy.deepcopy(_journal(core, root, sid))
    assert len(orig_j["entries"]) == 4

    def reset():
        jp.write_text(json.dumps(copy.deepcopy(orig_j), ensure_ascii=False), encoding="utf-8")

    # (a) payload 被改 → 040（journal/replay/show/verify/sessions/apply gate）
    bad = copy.deepcopy(orig_j); bad["entries"][0]["payload"]["action"]["preview"]["summary"] = "tampered"
    _write_journal(root, sid, bad)
    _fail(core, "action-journal", {"root": str(root), "session_id": sid}, "NF-ACT-040")
    _fail(core, "action-replay", {"root": str(root), "session_id": sid}, "NF-ACT-040")
    _fail(core, "action-show", {"root": str(root), "action_id": p1["action_id"]}, "NF-ACT-040")
    vf = _ok(core, "action-verify", {"root": str(root)})
    assert vf["ok"] is False and vf["issues"][0]["code"] == "NF-ACT-040"
    sl = _ok(core, "action-sessions", {"root": str(root)})
    assert sl["count"] == 0 and sl["invalid"][0]["code"] == "NF-ACT-040"
    reset()
    assert _ok(core, "action-verify", {"root": str(root)})["ok"] is True

    # (b) entry_digest 改 → 040
    bad = copy.deepcopy(orig_j); bad["entries"][1]["entry_digest"] = "0" * 64
    _write_journal(root, sid, bad)
    _fail(core, "action-journal", {"root": str(root), "session_id": sid}, "NF-ACT-040")
    reset()

    # (c) 删中间 entry → seq 断链 041
    bad = copy.deepcopy(orig_j); del bad["entries"][1]
    _write_journal(root, sid, bad)
    env = _fail(core, "action-journal", {"root": str(root), "session_id": sid}, "NF-ACT-041")
    assert env["exit"] == 3
    reset()

    # (d) 改 seq → 041
    bad = copy.deepcopy(orig_j); bad["entries"][3]["seq"] = 9
    _write_journal(root, sid, bad)
    _fail(core, "action-journal", {"root": str(root), "session_id": sid}, "NF-ACT-041")
    reset()

    # (e) 改 prev_digest → 041
    bad = copy.deepcopy(orig_j); bad["entries"][2]["prev_digest"] = "f" * 64
    _write_journal(root, sid, bad)
    _fail(core, "action-journal", {"root": str(root), "session_id": sid}, "NF-ACT-041")
    reset()

    # (f) 改 head_digest → 040
    bad = copy.deepcopy(orig_j); bad["head_digest"] = "a" * 64
    _write_journal(root, sid, bad)
    _fail(core, "action-journal", {"root": str(root), "session_id": sid}, "NF-ACT-040")
    reset()

    # (g) 改 journal_digest → 040
    bad = copy.deepcopy(orig_j); bad["journal_digest"] = "b" * 64
    _write_journal(root, sid, bad)
    _fail(core, "action-journal", {"root": str(root), "session_id": sid}, "NF-ACT-040")
    reset()

    # (h) 坏 JSON → 042（读 op fail-closed；verify/sessions 记 issue）
    jp.write_text("{not-json", encoding="utf-8")
    _fail(core, "action-journal", {"root": str(root), "session_id": sid}, "NF-ACT-042")
    _fail(core, "action-replay", {"root": str(root), "session_id": sid}, "NF-ACT-042")
    vf = _ok(core, "action-verify", {"root": str(root)})
    assert vf["ok"] is False and vf["issues"][0]["code"] == "NF-ACT-042"
    sl = _ok(core, "action-sessions", {"root": str(root)})
    assert sl["count"] == 0 and sl["invalid"][0]["code"] == "NF-ACT-042"
    reset()

    # (i) 能重算全链的恶意者改 preview 快照文本（重新算链通过）→ replay/verify 仍以 040 抓到快照 digest 不符
    bad = copy.deepcopy(orig_j)
    btxt = bad["entries"][0]["payload"]["action"]["preview"]["before_text"]
    bad["entries"][0]["payload"]["action"]["preview"]["before_text"] = btxt.replace("Old slot one.", "Fake slot one.")
    bad = _rechain(bad)
    _write_journal(root, sid, bad)
    assert _ok(core, "action-journal", {"root": str(root), "session_id": sid})["journal_digest"] == bad["journal_digest"]
    _fail(core, "action-replay", {"root": str(root), "session_id": sid}, "NF-ACT-040")
    vf = _ok(core, "action-verify", {"root": str(root)})
    assert vf["ok"] is False and any(i["code"] == "NF-ACT-040" for i in vf["issues"])
    reset()

    # 正常状态通过核验
    vf = _ok(core, "action-verify", {"root": str(root)})
    assert vf["ok"] is True and vf["checked_sessions"] == 1 and vf["checked_entries"] == 4
    assert vf["verify_digest"] == _digest({k: v for k, v in vf.items() if k != "verify_digest"})

    # (j) live 漂移：replay ok=false + 020；verify ok=false + 020；undo/apply 020 零写
    live = _live(root); live["slots"][0]["text"] = "External drift."
    (root / DOC_REL).write_bytes(_canon(live))
    drift_bytes = (root / DOC_REL).read_bytes()
    rp = _replay(core, root, sid)
    assert rp["ok"] is False and any(i["code"] == "NF-ACT-020" for i in rp["issues"])
    assert rp["states"][0]["matches_live"] is False and rp["states"][0]["matches_journal"] is True
    vf = _ok(core, "action-verify", {"root": str(root)})
    assert vf["ok"] is False and any(i["code"] == "NF-ACT-020" for i in vf["issues"])
    _fail(core, "action-undo", {"root": str(root), "action_id": p2["action_id"], "confirm": True, "at": AT3}, "NF-ACT-020")
    assert (root / DOC_REL).read_bytes() == drift_bytes
    # 已 applied 的动作在漂移的目标上再 apply → NF-ACT-020 零写（不是 005：状态已是 applied 先撞 stale）
    _fail(core, "action-apply", {"root": str(root), "action_id": p2["action_id"], "confirm": True, "at": AT3}, "NF-ACT-020")
    assert (root / DOC_REL).read_bytes() == drift_bytes


# ---------------------------------------------------------------- q12

def test_q12_no_direct_write_only_registered_ops_provenance_append_only(core, tmp_path):
    root = _fresh(tmp_path)
    before = _tree(root)
    # 只读 op / 只读 kind / 被拒请求：全部零写
    _ok(core, "action-kinds", {})
    _ok(core, "action-sessions", {"root": str(root)})
    _ok(core, "action-verify", {"root": str(root)})
    _preview(core, root, "query", {"query": "Old"})
    _preview(core, root, "validate", {})
    _fail(core, "action-preview", {"root": str(root), "kind": "append-text", "target": DOC_REL, "args": {"text": "x"}, "actor": ACTOR}, "NF-ACT-002")
    assert _tree(root) == before and not (root / "agent-sessions").exists()

    # AI 只能经注册 op 改：source 里 ACTION_KINDS 恰好 5 个、无 append-text；dispatch 里 12 个 action-*，无 append-text
    src = (REPO / "app" / "core" / "src" / "ai_action.rs").read_text(encoding="utf-8")
    import re
    m = re.search(r"pub const ACTION_KINDS: \[&str; 5\] = \[([^\]]+)\];", src)
    assert m, "ACTION_KINDS const missing"
    assert re.findall(r"\"([a-z-]+)\"", m.group(1)) == ["slot-edit", "block-rewrite", "suggestion-insert", "query", "validate"]
    dispatch = (REPO / "app" / "core" / "src" / "ops" / "mod.rs").read_text(encoding="utf-8")
    action_handlers = re.findall(r"\"(action-[a-z-]+)\"\s*=>\s*crate::ai_action::", dispatch)
    assert sorted(action_handlers) == sorted(READ_OPS + WRITE_OPS), action_handlers
    assert "append-text" not in dispatch and "append_text" not in dispatch
    # 注册表里也没有自由写 op
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]
    assert not any(("append" in o["name"] and o["name"].startswith("action")) for o in tools)
    assert not any(o["name"] in ("append-text", "write-text", "ai-write") for o in tools)

    # provenance：actor{agent,model,provider,note}、by、at、event.by 全保留；AI 改稿只能经 preview→apply
    actor = {"agent": "agent:prov", "model": "prov-model", "provider": "acme", "note": "unit test"}
    p = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "Provenance edit."}, actor=actor, by="reviewer", at=AT, goal="provenance session")
    sid = p["session_id"]
    assert p["actor"]["agent"] == "agent:prov" and p["actor"]["model"] == "prov-model" and p["actor"]["provider"] == "acme"
    assert p["by"] == "reviewer" and p["created_at"] == AT
    assert _live_digest(root) == _digest(DOC), "preview 不得改真源"
    j = _journal(core, root, sid)
    assert j["actor"]["agent"] == "agent:prov" and j["goal"] == "provenance session"
    assert j["entries"][0]["by"] == "reviewer" and j["entries"][0]["at"] == AT
    assert j["entries"][0]["payload"]["action"]["actor"] == p["actor"]
    # apply → undo → redo → reject（另一条）→ session-undo，全程只追加
    j_prev = j
    a = _apply(core, root, p["action_id"], by="applier", at=AT2)
    assert a["applied_by"] == "applier"
    j = _journal(core, root, sid)
    assert j["entries"][:len(j_prev["entries"])] == j_prev["entries"]
    assert j["entries"][-1]["event"] == "apply" and j["entries"][-1]["by"] == "applier"
    j_prev = j
    _ok(core, "action-undo", {"root": str(root), "action_id": p["action_id"], "confirm": True, "at": AT3})
    j = _journal(core, root, sid)
    assert j["entries"][:len(j_prev["entries"])] == j_prev["entries"] and j["entries"][-1]["event"] == "undo"
    j_prev = j
    _ok(core, "action-redo", {"root": str(root), "action_id": p["action_id"], "confirm": True, "at": AT3})
    j = _journal(core, root, sid)
    assert j["entries"][:len(j_prev["entries"])] == j_prev["entries"] and j["entries"][-1]["event"] == "redo"
    j_prev = j
    p2 = _preview(core, root, "block-rewrite", {"block_id": "b_01", "text": "To be rejected."}, session_id=sid, at=AT3)
    _ok(core, "action-reject", {"root": str(root), "action_id": p2["action_id"], "reason": "not now", "at": AT3})
    d_after_reject = _live_digest(root)
    j = _journal(core, root, sid)
    assert j["entries"][:len(j_prev["entries"])] == j_prev["entries"] and j["entries"][-1]["event"] == "reject"
    assert d_after_reject == a["result_digest"]
    j_prev = j
    su = _ok(core, "action-session-undo", {"root": str(root), "session_id": sid, "to_seq": 0, "confirm": True, "at": AT4})
    j = _journal(core, root, sid)
    assert j["entries"][:len(j_prev["entries"])] == j_prev["entries"]
    assert len(j["entries"]) == len(j_prev["entries"]) + 1 and j["entries"][-1]["event"] == "undo"
    assert _live_digest(root) == _digest(DOC)
    # 全部 session 只存在于 agent-sessions/<sid>/journal.json（无其它旁路状态文件）
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert files == ["agent-sessions/%s/journal.json" % sid, DOC_REL], files


# ---------------------------------------------------------------- q13

def test_q13_cli_flow_consent_matrix_and_same_digest(core, tmp_path):
    root_cli = _fresh(tmp_path, "cli-root")
    root_core = _fresh(tmp_path, "core-root")
    kinds_cli = _cli_ok("action", "kinds")
    kinds_core = _ok(core, "action-kinds", {})
    assert kinds_cli["kinds_digest"] == kinds_core["kinds_digest"] and kinds_cli["count"] == 5

    args = {"slot": "SLT-02", "text": "CLI slot edit."}
    args_s = json.dumps(args, ensure_ascii=False)
    pv_cli = _cli_ok("action", "preview", "--root", str(root_cli), "--kind", "slot-edit", "--target", DOC_REL, "--args", args_s,
                     "--actor", "agent:pytest", "--model", "model-a", "--provider", "acme", "--at", AT, "--by", "pytest", "--goal", "cli parity")
    pv_core = _preview(core, root_core, "slot-edit", args, actor=ACTOR, by="pytest", at=AT, goal="cli parity")
    _js("nf-ai-action", pv_cli)
    for k in ("action_id", "session_id", "seq", "status", "kind"):
        assert pv_cli[k] == pv_core[k], k
    assert pv_cli["preview"]["before_digest"] == pv_core["preview"]["before_digest"]
    assert pv_cli["preview"]["after_digest"] == pv_core["preview"]["after_digest"]
    assert pv_cli["preview"]["diff"] == pv_core["preview"]["diff"]
    assert pv_cli["preview"]["affected"] == pv_core["preview"]["affected"]
    aid = pv_cli["action_id"]; sid = pv_cli["session_id"]
    # CLI 只读与 core 同 digest
    assert _cli_ok("action", "show", aid, "--root", str(root_cli))["preview"] == _ok(core, "action-show", {"root": str(root_core), "action_id": aid})["preview"]
    assert _cli_ok("action", "journal", sid, "--root", str(root_cli))["journal_digest"] == _ok(core, "action-journal", {"root": str(root_core), "session_id": sid})["journal_digest"]
    assert _cli_ok("action", "replay", sid, "--root", str(root_cli))["replay_digest"] == _ok(core, "action-replay", {"root": str(root_core), "session_id": sid})["replay_digest"]
    assert _cli_ok("action", "sessions", "--root", str(root_cli))["sessions_digest"] == _ok(core, "action-sessions", {"root": str(root_core)})["sessions_digest"]
    assert _cli_ok("action", "verify", "--root", str(root_cli))["verify_digest"] == _ok(core, "action-verify", {"root": str(root_core)})["verify_digest"]

    # CLI apply 缺 --confirm → NF-ACT-030 exit 3 零写
    t0 = _tree(root_cli)
    env = _cli_err("action", "apply", aid, "--root", str(root_cli), "--at", AT2)
    assert env["error"]["code"] == "NF-ACT-030" and env["exit"] == 3
    assert _tree(root_cli) == t0
    # CLI apply --confirm 与 core 同 result_digest/journal_digest
    ap_cli = _cli_ok("action", "apply", aid, "--root", str(root_cli), "--confirm", "--by", "pytest", "--at", AT2)
    ap_core = _apply(core, root_core, aid, by="pytest", at=AT2)
    assert ap_cli["result_digest"] == ap_core["result_digest"] == pv_core["preview"]["after_digest"]
    assert _live_digest(root_cli) == _live_digest(root_core) == ap_cli["result_digest"]
    assert _cli_ok("action", "journal", sid, "--root", str(root_cli))["journal_digest"] == _ok(core, "action-journal", {"root": str(root_core), "session_id": sid})["journal_digest"]
    # CLI undo / redo 同结果
    un_cli = _cli_ok("action", "undo", aid, "--root", str(root_cli), "--confirm", "--by", "pytest", "--at", AT3)
    un_core = _ok(core, "action-undo", {"root": str(root_core), "action_id": aid, "confirm": True, "by": "pytest", "at": AT3})
    assert un_cli["status"] == un_core["status"] == "undone" and _live_digest(root_cli) == _live_digest(root_core) == _digest(DOC)
    rd_cli = _cli_ok("action", "redo", aid, "--root", str(root_cli), "--confirm", "--by", "pytest", "--at", AT3)
    rd_core = _ok(core, "action-redo", {"root": str(root_core), "action_id": aid, "confirm": True, "by": "pytest", "at": AT3})
    assert rd_cli["redo_count"] == rd_core["redo_count"] == 1 and rd_cli["result_digest"] == rd_core["result_digest"]
    # CLI query / validate 只读与 core 同 result_digest，且零写
    t1 = _tree(root_cli)
    q_cli = _cli_ok("action", "preview", "--root", str(root_cli), "--kind", "query", "--target", DOC_REL, "--args", '{"query":"SLT"}', "--actor", "agent:pytest", "--at", AT)
    q_core = _preview(core, root_core, "query", {"query": "SLT"}, at=AT)
    assert q_cli["result_digest"] == q_core["result_digest"] and _tree(root_cli) == t1
    v_cli = _cli_ok("action", "preview", "--root", str(root_cli), "--kind", "validate", "--target", DOC_REL, "--args", '{"required_terms":["CLI slot edit"]}', "--actor", "agent:pytest", "--at", AT)
    v_core = _preview(core, root_core, "validate", {"required_terms": ["CLI slot edit"]}, at=AT)
    assert v_cli["result_digest"] == v_core["result_digest"] and v_cli["result"]["valid"] is True and _tree(root_cli) == t1
    # CLI reject 新 preview（无 --session，按 action_id 定位）
    p2_cli = _cli_ok("action", "preview", "--root", str(root_cli), "--kind", "block-rewrite", "--target", DOC_REL, "--args", json.dumps({"block_id": "b_02", "text": "CLI reject me."}, ensure_ascii=False), "--actor", "agent:pytest", "--model", "model-a", "--provider", "acme", "--session", sid, "--at", AT3, "--by", "pytest")
    p2_core = _preview(core, root_core, "block-rewrite", {"block_id": "b_02", "text": "CLI reject me."}, session_id=sid, at=AT3)
    assert p2_cli["action_id"] == p2_core["action_id"]
    env = _cli_err("action", "reject", p2_cli["action_id"], "--root", str(root_cli), "--reason", "  ")
    assert env["error"]["code"] == "NF-ACT-031" and env["exit"] == 3
    rj_cli = _cli_ok("action", "reject", p2_cli["action_id"], "--root", str(root_cli), "--reason", "not wanted", "--at", AT3)
    rj_core = _ok(core, "action-reject", {"root": str(root_core), "action_id": p2_core["action_id"], "reason": "not wanted", "at": AT3, "by": "user"})
    assert rj_cli["status"] == rj_core["status"] == "rejected"
    # CLI session-undo 到初始 与 core 同 receipt_digest
    su_cli = _cli_ok("action", "session-undo", sid, "--root", str(root_cli), "--to-seq", "0", "--confirm", "--at", AT4, "--by", "user")
    su_core = _ok(core, "action-session-undo", {"root": str(root_core), "session_id": sid, "to_seq": 0, "confirm": True, "at": AT4, "by": "user"})
    assert su_cli["receipt_digest"] == su_core["receipt_digest"]
    assert _live_digest(root_cli) == _live_digest(root_core) == _digest(DOC)
    # CLI 错误：append-text → NF-ACT-002；不存在的动作 → NF-ACT-004；无效 session → argparse/001
    env = _cli_err("action", "preview", "--root", str(root_cli), "--kind", "append-text", "--target", DOC_REL, "--args", '{"text":"x"}', "--actor", "agent:pytest")
    assert env["error"]["code"] == "NF-ACT-002"
    env = _cli_err("action", "show", "aa_" + "0" * 16, "--root", str(root_cli))
    assert env["error"]["code"] == "NF-ACT-004"
    env = _cli_err("action", "apply", "aa_" + "0" * 16, "--root", str(root_cli), "--confirm")
    assert env["error"]["code"] == "NF-ACT-004"
    # CLI/core 恢复后的 live 一致
    assert _live_digest(root_cli) == _live_digest(root_core)

    # consent / 权限矩阵：读 op 全 none；写 op 全 fs_write + edit + consent_required
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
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
    # MCP 写闸（无 consent / 无 edit grant → 拒）见 desktop/tests/test_mcp_ops.py::TestAiActionMcp


# ---------------------------------------------------------------- q14

def test_q14_studio_static_accessibility_performance_and_regression(core, tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    win = REPO / "app" / "windows" / "src"
    svc = (win / "NFStudio.App.Core" / "AiActionsService.cs").read_text(encoding="utf-8")
    assert "class AiActionsService" in svc and "confirm" in svc and "_home" in svc
    for op in READ_OPS + WRITE_OPS:
        assert ('"' + op + '"') in svc, f"AiActionsService 未调 {op}"
    xaml = (win / "NFStudio.App" / "Pages" / "AiActionsPage.xaml").read_text(encoding="utf-8")
    cs = (win / "NFStudio.App" / "Pages" / "AiActionsPage.xaml.cs").read_text(encoding="utf-8")
    assert xaml.count("AutomationProperties.Name=") >= 20, xaml.count("AutomationProperties.Name=")
    assert "AutomationProperties.LiveSetting" in xaml
    assert xaml.count("AccessKey=") >= 12 and xaml.count("TabIndex=") >= 20
    for k in ("类型化", "白名单", "append-text", "preview", "before_digest", "after_digest", "affected", "diff", "journal", "replay", "verify", "undo", "redo", "session-undo",
              "NF-ACT-002", "NF-ACT-030", "NF-ACT-020", "NF-ACT-040", "NF-ACT-041", "NF-ACT-031"):
        assert k in xaml or k in cs, k
    for k in ("OnPageKeyDown", "VirtualKey.Escape", "VirtualKey.Enter", "OnKinds", "OnPreview", "OnShow", "OnJournal", "OnSessions",
              "OnReplay", "OnVerify", "OnApply", "OnUndo", "OnRedo", "OnReject", "OnSessionUndo", "ShowIssues", "RenderAction", "RenderDiff"):
        assert k in cs, k
    appsvc = "\n".join((win / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "AiActionsService? AiActions" in appsvc and "new AiActionsService(_client, home)" in appsvc and "_next.AiActions = new AiActionsService(_client, home);" in appsvc
    mwx = (win / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "AiActionsNav" in mwx and "OnAiActions" in mwx
    assert "OnAiActions" in mwcs and "typeof(AiActionsPage)" in mwcs
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "WinUI 构建 / UI smoke / 屏幕读屏器未跑" in cli_doc
    assert "WinUI 构建 / UI smoke / 屏幕读屏器未跑" in contract
    assert "未跑" in cli_doc and "未跑" in contract

    # 性能：15 轮 preview+apply（每轮新文本），replay/verify 全量
    root = _fresh(tmp_path, "perf")
    ptimes = []; atimes = []
    sid = None
    for i in range(15):
        req = {"root": str(root), "kind": "slot-edit", "target": DOC_REL, "args": {"slot": "SLT-01", "text": "Perf edit %02d." % i},
               "actor": ACTOR, "at": AT, "by": "pytest"}
        if sid:
            req["session_id"] = sid
        t0 = time.perf_counter()
        p = _ok(core, "action-preview", req)
        ptimes.append(time.perf_counter() - t0)
        sid = p["session_id"]
        t0 = time.perf_counter()
        _ok(core, "action-apply", {"root": str(root), "action_id": p["action_id"], "confirm": True, "at": AT2, "by": "pytest"})
        atimes.append(time.perf_counter() - t0)
    ptimes.sort(); atimes.sort()
    p95_preview = ptimes[int(len(ptimes) * 0.95) - 1]
    p95_apply = atimes[int(len(atimes) * 0.95) - 1]
    perf_results.append(perf_gate.check_samples("v6_47_e2e.p95_preview.p95", budget_ms=1200.0, metric="p95", samples_ms=[(p95_preview) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_47_e2e.p95_apply.p95", budget_ms=1200.0, metric="p95", samples_ms=[(p95_apply) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    rp = _replay(core, root, sid)
    replay_total = time.perf_counter() - t0
    assert rp["ok"] is True and rp["total_seq"] == 30 and len(rp["steps"]) == 30
    perf_results.append(perf_gate.check_samples("v6_47_e2e.replay_total.max", budget_ms=2000.0, metric="max", samples_ms=[(replay_total) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    vf = _ok(core, "action-verify", {"root": str(root)})
    verify_total = time.perf_counter() - t0
    assert vf['ok'] is True and vf['checked_entries'] == 30
    perf_results.append(perf_gate.check_samples("v6_47_e2e.verify_total.max", budget_ms=2000.0, metric="max", samples_ms=[(verify_total) * 1000.0], environment=_perf_env))
    t0 = time.perf_counter()
    su = _ok(core, "action-session-undo", {"root": str(root), "session_id": sid, "to_seq": 0, "confirm": True, "at": AT4})
    su_total = time.perf_counter() - t0
    assert su['changed'] is True and len(su['undone_action_ids']) == 15
    perf_results.append(perf_gate.check_samples("v6_47_e2e.su_total.max", budget_ms=3000.0, metric="max", samples_ms=[(su_total) * 1000.0], environment=_perf_env))
    assert _live_digest(root) == _digest(DOC)
    assert _replay(core, root, sid)["ok"] is True

    # 既有面回归：V6-29/34 交付形态/模板摘要、V6-44 可变项、V6-45 槽位任务、V6-46 候选区语义未改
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
    task = {"schema": "nf-slot-task/1", "title": "V6-47 regression slot task",
            "slot": {"form_id": "cards", "unit_id": "cards", "path": "units.cards", "template_id": "tmpl_cards_start"},
            "input_refs": [{"kind": "template", "id": "tmpl_cards_start", "digest": T_CARDS}, {"kind": "source", "id": "src_cost", "digest": "a" * 64}],
            "context_refs": [{"kind": "form", "id": "cards", "digest": F_CARDS}],
            "output_schema": {"type": "object", "additionalProperties": False, "required": ["text"], "properties": {"text": {"type": "string", "minLength": 12, "maxLength": 80}}},
            "constraints": [{"id": "len_text", "kind": "length_max", "path": "$.text", "value": 80}], "acceptance": [{"id": "has_text", "kind": "schema_required", "path": "$", "fields": ["text"]}]}
    r45 = _ok(core, "slot-task-submit", {"root": str(root), "task": task, "output": {"text": "V6-45 槽位任务输出仍被接受正常"}, "model": {"provider": "acme", "name": "m45"}})
    assert r45["status"] == "accepted" and r45["schema"] == "nf-slot-task-submission/1"
    cl = _ok(core, "candidate-list", {"root": str(root)})
    assert cl["count"] == 0 and cl["invalid"] == []
    stems = sorted(p.name[:-len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383
    print(f"[V6-47 perf] preview p95={p95_preview:.3f}s; apply p95={p95_apply:.3f}s; replay30={replay_total:.3f}s; verify30={verify_total:.3f}s; session-undo15={su_total:.3f}s")
    perf_gate.enforce(perf_results)
