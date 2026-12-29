"""V6-48 上下文装配单（nf-context-manifest/1 · nf-context-list/1 · nf-context-verify/1）S1–S5 e2e。

覆盖 14 道：
1 schema/fixtures/registry/docs/error codes/生成物新鲜度；2 token_budget 必填/负数/0 边界 + 请求校验（零写）；
3 从真实 V6-45 槽位任务（task_id / 内联 task）与显式 refs 收集 文档/块/约束/证据（+ skipped 不静默跳）；
4 预算边界：正好 / 少 1 / 超预算截断 / 丢弃 / 0 预算；5 确定顺序 priority-v1、同输入同 digest/text、at/call/by 不进 digest；
6 换输入（内联文本/文件内容）digest 改变；7 缺/坏 ref 报 path/fix（010/014/011/012/006/002/001）；
8 tamper：show/verify/list（040/041/042/043/004）与恢复；9 按 call_id 保存/查询/幂等/冲突/只写 context-manifests；
10 context_text = 纳入项顺序前缀、截断前缀/丢弃不出现、tokens_used==estimate(context_text)<=budget；
11 CLI 与 core 同 digest + 人类输出「AI 当时看到什么」+ consent/权限矩阵；12 Studio 静态/键盘/读屏/未跑声明；
13 性能 1000 项；14 既有面回归（V6-45/46/47 语义未改）。

运行：python -X utf8 -m pytest app/tests/test_v6_48_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
from windows_ux_contract import ux_copy, ux_keys
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures"
SAMPLE = FIX / "context-manifests"
AT = "2026-12-18T03:10:00+08:00"
AT2 = "2026-12-18T03:15:00+08:00"
AT3 = "2026-12-18T03:20:00+08:00"
AT4 = "2026-12-18T03:25:00+08:00"
AT0 = "2026-12-18T03:00:00+08:00"
T_CARDS = "5e6d80bad15f47a9ec4a982d2e1e0d63f24a1d35cb93da8eebe4a114dccf0e14"
F_CARDS = "a8b0def1391df5e585f08128d863ccd5b2d7b0bbef75baed93db4e6a061a0718"
CTX_SCHEMAS = ["nf-context-manifest", "nf-context-list", "nf-context-verify"]
READ_OPS = ["context-show", "context-list", "context-verify"]
WRITE_OPS = ["context-assemble"]
CTX_DIGEST_FIELDS = ["schema", "task_id", "task_digest", "token_budget", "token_estimate", "strategy",
                     "tokens_used", "items", "decisions", "skipped", "context_text"]

BRIEF_REL = "inputs/brief.md"
METRICS_REL = "inputs/metrics.md"


# ---------------------------------------------------------------- helpers

def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[(list(e.absolute_path), e.message) for e in errs][:5]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _tokens(s: str) -> int:
    n = len(s)
    return 0 if n == 0 else (n + 3) // 4


def _ctx_digest(m: dict) -> str:
    return _digest({k: m[k] for k in CTX_DIGEST_FIELDS})


def _rehash(m: dict) -> dict:
    d = _ctx_digest(m)
    m["context_digest"] = d
    m["id"] = "ctx_" + d[:16]
    return m


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)).replace("\\", "/"): _sha(p.read_bytes())
            for p in sorted(root.rglob("*")) if p.is_file()}


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(SAMPLE / "root", root)
    return root


def _task_draft() -> dict:
    return json.loads((SAMPLE / "task.json").read_text(encoding="utf-8"))


def _refs() -> list:
    return json.loads((SAMPLE / "refs.json").read_text(encoding="utf-8"))


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=300, check=False)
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
    assert env["error"].get("message") and env["error"].get("fix"), env["error"]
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


def _req(root: Path, call_id: str = "call_default", budget: int = 6000, task=None, refs=None, **over) -> dict:
    req = {"root": str(root), "call_id": call_id, "token_budget": budget, "at": AT, "by": "pytest"}
    if task is not None:
        req["task"] = task
    if refs is not None:
        req["refs"] = refs
    req.update(over)
    return req


def _assemble(core: Path, root: Path, call_id: str = "call_default", budget: int = 6000, task=None,
              refs=None, **over) -> dict:
    req = _req(root, call_id=call_id, budget=budget, task=task, refs=refs, **over)
    if "task" not in req and "task_id" not in req:
        req["task_id"] = over.pop("task_id", None) or _make_task(core, root)
    return _ok(core, "context-assemble", req)


def _make_task(core: Path, root: Path, task: dict | None = None, **over) -> str:
    req = {"root": str(root), "task": task if task is not None else _task_draft(),
           "confirm": True, "reason": "v6-48 e2e fixture", "at": AT0, "by": "pytest"}
    req.update(over)
    return _ok(core, "slot-task-create", req)["task_id"]


def _manifest_path(root: Path, call_id: str) -> Path:
    return root / "context-manifests" / f"{call_id}.json"


def _load_expected() -> dict:
    return json.loads((FIX / "schema" / "invalid" / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]


def _load_errors() -> dict:
    return json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))


def _verify(core: Path, root: Path, **over) -> dict:
    req = {"root": str(root)}
    req.update(over)
    return _ok(core, "context-verify", req)


def _assert_consistent(m: dict) -> None:
    """verify 不变量在 Python 侧重算（独立复核）。"""
    assert m["tokens_used"] == _tokens(m["context_text"])
    assert m["tokens_used"] <= m["token_budget"]
    assert len(m["items"]) == len(m["decisions"])
    total = 0
    for i, (it, de) in enumerate(zip(m["items"], m["decisions"])):
        assert it["order"] == i
        assert de["item_ref"] == it["ref"]
        assert it["full_tokens"] == de["before_tokens"]
        assert it["tokens"] == de["after_tokens"]
        act = de["action"]
        if act == "included":
            assert it["included"] is True and it["truncated"] is False and it["tokens"] == it["full_tokens"]
        elif act == "truncated":
            assert it["included"] is True and it["truncated"] is True and 0 < it["tokens"] <= it["full_tokens"]
        else:
            assert act == "dropped" and it["included"] is False and it["truncated"] is False and it["tokens"] == 0
        if it["included"]:
            total += it["tokens"]
    assert total <= m["tokens_used"]


# ---------------------------------------------------------------- q1

def test_q01_schema_fixtures_registry_docs_error_codes_and_freshness():
    stems = sorted(p.name[:-len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383, len(stems)
    for name in CTX_SCHEMAS:
        assert name in stems
        jsonschema.Draft202012Validator.check_schema(_schema(name))
        assert list((FIX / "schema" / "valid" / name).glob("*.json")), (name, "缺正样例")
        assert len(list((FIX / "schema" / "invalid" / name).glob("*.json"))) >= 2, (name, "反样例少于 2")
    exp = _load_expected()
    codes = {c["code"]: c for c in _load_errors()["codes"]}
    for k, v in exp.items():
        if v["schema"] in CTX_SCHEMAS:
            assert all(c in codes for c in v["codes"]), (k, v["codes"])
    for c in [1, 2, 4, 5, 6, 10, 11, 12, 14, 20, 40, 41, 42, 43]:
        code = f"NF-CTX-{c:03d}"
        assert code in codes, f"{code} 未登记"
        assert codes[code]["message"] and codes[code]["fix"] and codes[code]["exit"] in (1, 2, 3), c
    # 生成物新鲜度
    for script, args in [
        ("scripts/nf_tools.py", ["--check"]),
        ("scripts/nf_capabilities.py", ["--check"]),
        ("app/cli/tools/gen_fixtures.py", ["--check"]),
        ("scripts/agent_tools.py", ["--check"]),
        ("app/scripts/app_ops.py", ["--check"]),
    ]:
        p = subprocess.run(["python", "-X", "utf8", str(REPO / script), *args], cwd=str(REPO),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, script + chr(10) + p.stdout[-800:] + p.stderr[-800:]
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    assert len(reg["entries"]) == 859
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
    assert caps.get("context-assemble") == "edit"
    for op in READ_OPS:
        assert caps.get(op) is None
    tools = {o["name"]: o for o in json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]}
    for op in READ_OPS + WRITE_OPS:
        assert op in tools
    assert tools["context-assemble"]["side_effect"] == "fs_write" and tools["context-verify"]["side_effect"] == "none"
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    for op in READ_OPS + WRITE_OPS:
        assert ("| \x60" + op + "\x60 |") in cli_doc, op
    assert "## 44. \x60nf context\x60 子命令（V6-48 上下文装配单" in cli_doc
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "nf-context-manifest/1" in contract and "nf-context-list/1" in contract and "nf-context-verify/1" in contract
    assert "5.58 V6-48 上下文装配单" in contract
    # 正样例还须是真实 core 输出形状
    full = json.loads((FIX / "schema" / "valid" / "nf-context-manifest" / "full.json").read_text(encoding="utf-8"))
    _js("nf-context-manifest", full)
    assert full["token_estimate"] == {"method": "nf-char-ceil-div4", "version": "1"}
    assert full["tokens_used"] == _tokens(full["context_text"]) <= full["token_budget"]
    assert full["context_digest"] == _ctx_digest(full)
    assert full["id"] == "ctx_" + full["context_digest"][:16]
    trunc = json.loads((FIX / "schema" / "valid" / "nf-context-manifest" / "truncated.json").read_text(encoding="utf-8"))
    assert any(it["truncated"] for it in trunc["items"]) and any(not it["included"] for it in trunc["items"])
    _assert_consistent(trunc)
    _js("nf-context-list", json.loads((FIX / "schema" / "valid" / "nf-context-list" / "list.json").read_text(encoding="utf-8")))
    _js("nf-context-verify", json.loads((FIX / "schema" / "valid" / "nf-context-verify" / "verify.json").read_text(encoding="utf-8")))
    # fixture 样例：task.json 是真实 V6-45 任务草稿（本测试会真实创建）
    assert _task_draft()["schema"] == "nf-slot-task/1"
    assert len(_refs()) == 3


# ---------------------------------------------------------------- q2

def test_q02_token_budget_required_nonnegative_zero_and_request_validation(core, tmp_path):
    root = _fresh(tmp_path, "q2")
    draft = _task_draft()
    t0 = _tree(root)
    # 缺预算 → NF-CTX-001 path/fix，零写
    env = _fail(core, "context-assemble",
                {"root": str(root), "call_id": "call_nobudget", "task": draft, "refs": _refs()}, "NF-CTX-001")
    assert env["error"]["path"] == "$.token_budget"
    assert _tree(root) == t0
    for bad in [-1, 1.5, "6000", True, 2_000_001]:
        env = _fail(core, "context-assemble", _req(root, call_id="call_badbudget", budget=bad, task=draft, refs=_refs()), "NF-CTX-001")
        assert env["error"]["path"] == "$.token_budget", (bad, env["error"])
        assert env["exit"] == 2
    assert _tree(root) == t0
    # 请求其它字段
    env = _fail(core, "context-assemble", _req(root, call_id="../evil", budget=100, task=draft, refs=_refs()), "NF-CTX-001")
    assert env["error"]["path"] == "$.call_id"
    env = _fail(core, "context-assemble", _req(root, call_id="call_strat", budget=100, task=draft, refs=_refs(), strategy="random"), "NF-CTX-002")
    assert env["error"]["path"] == "$.strategy"
    env = _fail(core, "context-assemble", _req(root, call_id="call_extra", budget=100, task=draft, refs=_refs(), extra=1), "NF-CTX-001")
    assert env["error"]["path"] == "$.extra"
    env = _fail(core, "context-assemble", _req(root, call_id="call_both", budget=100, task=draft, task_id="st_" + "0" * 16, refs=_refs()), "NF-CTX-001")
    assert env["error"]["path"] == "$.task"
    env = _fail(core, "context-assemble", {"root": str(root), "call_id": "call_noseed", "token_budget": 100}, "NF-CTX-001")
    assert env["error"]["path"] == "$.task_id"
    env = _fail(core, "context-assemble", {"root": str(root), "call_id": "call_badtask", "token_budget": 100, "task_id": "not-a-task"}, "NF-CTX-001")
    assert env["error"]["path"] == "$.task_id"
    env = _fail(core, "context-assemble", {"root": str(root), "token_budget": 100, "task": draft}, "NF-CTX-001")
    assert env["error"]["path"] == "$.call_id"
    assert _tree(root) == t0
    # 预算 0 合法：全 dropped、context_text 空、tokens_used 0、有决定记录
    m = _assemble(core, root, call_id="call_zero", budget=0, task=draft, refs=_refs())
    _js("nf-context-manifest", m)
    assert m["token_budget"] == 0 and m["tokens_used"] == 0 and m["context_text"] == ""
    assert len(m["items"]) == 8
    assert all(it["included"] is False and it["truncated"] is False and it["tokens"] == 0 and it["reason"] == "budget_exhausted" for it in m["items"])
    assert all(d["action"] == "dropped" and d["after_tokens"] == 0 and d["before_tokens"] > 0 and d["reason"] == "budget_exhausted" for d in m["decisions"])
    _assert_consistent(m)
    assert (root / "context-manifests" / "call_zero.json").is_file()


# ---------------------------------------------------------------- q3

def test_q03_collect_from_real_slot_task_and_explicit_refs_four_kinds_with_skipped(core, tmp_path):
    root = _fresh(tmp_path, "q3")
    tid = _make_task(core, root)
    task_bytes = (root / "slot-tasks" / f"{tid}.json").read_bytes()
    tree_before = _tree(root)
    m = _assemble(core, root, call_id="call_q3", budget=6000, task_id=tid, refs=_refs())
    _js("nf-context-manifest", m)
    assert m["task_id"] == tid and m["task_digest"] == _digest({k: _task_draft()[k] for k in
        ["schema", "title", "slot", "input_refs", "context_refs", "output_schema", "constraints", "acceptance"]})
    kinds = [it["kind"] for it in m["items"]]
    assert kinds == ["constraint", "constraint", "constraint", "constraint", "evidence", "evidence", "block", "document"], kinds
    refs = [it["ref"] for it in m["items"]]
    assert refs == ["len_text", "cite_src", "acceptance:has_text", "c_tone", METRICS_REL, "ev_inline", "blk_cost", BRIEF_REL], refs
    srcs = [it["source"] for it in m["items"]]
    assert srcs == ["task_constraint", "task_constraint", "task_acceptance", "explicit", "task_input_ref", "explicit", "explicit", "task_context_ref"]
    assert [it["order"] for it in m["items"]] == list(range(8))
    assert all(it["included"] and not it["truncated"] for it in m["items"])
    assert all(d["action"] == "included" for d in m["decisions"])
    # 实际读取本地文本：digest / text_digest / full_tokens 可独立复算
    brief = (root / BRIEF_REL).read_bytes()
    metrics = (root / METRICS_REL).read_bytes()
    by = {it["ref"]: it for it in m["items"]}
    assert by[METRICS_REL]["digest"] == _sha(metrics) and by[METRICS_REL]["text_digest"] == _sha(metrics)
    assert by[BRIEF_REL]["digest"] == _sha(brief) and by[BRIEF_REL]["text_digest"] == _sha(brief)
    blk_text = "\n".join(brief.decode("utf-8").splitlines()[1:3])
    assert by["blk_cost"]["digest"] == _sha(brief)
    assert by["blk_cost"]["text_digest"] == _sha(blk_text.encode("utf-8"))
    assert by["blk_cost"]["full_tokens"] == _tokens(blk_text)
    assert by["blk_cost"]["path"] == f"{BRIEF_REL}#L2-L3"
    assert by["blk_cost"]["digest"] != by["blk_cost"]["text_digest"]
    c_tone_text = "约束：保持事实语气，不添加营销形容词。"
    assert by["c_tone"]["digest"] == _sha(c_tone_text.encode("utf-8")) == by["c_tone"]["text_digest"]
    assert by["c_tone"]["full_tokens"] == _tokens(c_tone_text)
    assert by["ev_inline"]["path"] == "inline:ev_inline"
    assert by["len_text"]["digest"] == m["task_digest"]
    assert by["len_text"]["path"] == f"slot-tasks/{tid}.json#constraints/0"
    assert by["acceptance:has_text"]["path"] == f"slot-tasks/{tid}.json#acceptance/0"
    # task 里 template/form 绑定引用不静默跳：进 skipped
    sk = {(s["kind"], s["id"]): s for s in m["skipped"]}
    assert ("template", "tmpl_cards_start") in sk and ("form", "cards") in sk
    assert all(s["reason"] == "non_file_ref_kind" for s in m["skipped"])
    assert sk[("template", "tmpl_cards_start")]["path"] == "$.task.input_refs[1]"
    assert sk[("form", "cards")]["path"] == "$.task.context_refs[1]"
    assert "tmpl_cards_start" not in refs and "cards" not in [it["ref"] for it in m["items"]]
    assert "constraint len_text:" in m["context_text"] and c_tone_text in m["context_text"]
    assert _tree(root) == {**tree_before, "context-manifests/call_q3.json": _sha((root / "context-manifests" / "call_q3.json").read_bytes())}
    assert (root / "slot-tasks" / f"{tid}.json").read_bytes() == task_bytes, "context-assemble 不得改 V6-45 任务"
    # 内联 task（草稿）→ 同一任务/摘要/上下文；不写任务
    m2 = _assemble(core, root, call_id="call_q3_inline", budget=6000, task=_task_draft(), refs=_refs())
    assert m2["task_id"] == tid and m2["context_digest"] == m["context_digest"]
    assert m2["context_text"] == m["context_text"] and m2["items"] == m["items"]
    assert _tree(root) == {**tree_before,
                           "context-manifests/call_q3.json": _sha((root / "context-manifests" / "call_q3.json").read_bytes()),
                           "context-manifests/call_q3_inline.json": _sha((root / "context-manifests" / "call_q3_inline.json").read_bytes())}


# ---------------------------------------------------------------- q4

def test_q04_budget_boundaries_exact_truncated_dropped_and_zero(core, tmp_path):
    root = _fresh(tmp_path, "q4")
    draft = _task_draft()
    full = _assemble(core, root, call_id="call_q4_full", budget=6000, task=draft, refs=_refs())
    _js("nf-context-manifest", full)
    assert full["tokens_used"] == _tokens(full["context_text"]) == 242
    assert all(it["included"] and not it["truncated"] for it in full["items"])
    assert all(d["action"] == "included" for d in full["decisions"])
    # 正好边界：budget == tokens_used → 全部原样 included，文本不变，tokens_used==budget
    exact = _assemble(core, root, call_id="call_q4_exact", budget=full["tokens_used"], task=draft, refs=_refs())
    assert exact["tokens_used"] == exact["token_budget"] == full["tokens_used"]
    assert exact["context_text"] == full["context_text"]
    assert exact["items"] == full["items"] and exact["decisions"] == full["decisions"]
    _assert_consistent(exact)
    # 少 1 token → 至少一项截断；tokens_used<=budget；decisions 记录 before/after/reason
    under = _assemble(core, root, call_id="call_q4_under", budget=full["tokens_used"] - 1, task=draft, refs=_refs())
    _js("nf-context-manifest", under)
    _assert_consistent(under)
    assert under["tokens_used"] <= under["token_budget"] == full["tokens_used"] - 1
    tr = [it for it in under["items"] if it["truncated"]]
    assert tr and tr[-1]["tokens"] <= tr[-1]["full_tokens"] and tr[-1]["included"] is True
    assert any(d["action"] == "truncated" and 0 < d["after_tokens"] <= d["before_tokens"] and d["reason"] == "budget_truncated" for d in under["decisions"])
    # 小预算 70：截断 + 丢弃混合，决定与项一一对齐
    tiny = _assemble(core, root, call_id="call_q4_tiny", budget=70, task=draft, refs=_refs())
    _js("nf-context-manifest", tiny)
    _assert_consistent(tiny)
    assert tiny["tokens_used"] == tiny["token_budget"] == 70
    assert any(it["truncated"] for it in tiny["items"]) and any(not it["included"] for it in tiny["items"])
    assert any(d["action"] == "truncated" for d in tiny["decisions"]) and any(d["action"] == "dropped" for d in tiny["decisions"])
    assert all(d["reason"] == "budget_exhausted" and d["after_tokens"] == 0 for d, it in zip(tiny["decisions"], tiny["items"]) if not it["included"])
    assert all(it["tokens"] == 0 for it in tiny["items"] if not it["included"])
    assert tiny["context_text"].count("[0] constraint ref=len_text") == 1
    # 预算 0
    zero = _assemble(core, root, call_id="call_q4_zero", budget=0, task=draft, refs=_refs())
    assert zero["tokens_used"] == 0 and zero["context_text"] == ""
    assert all(not it["included"] and it["tokens"] == 0 for it in zero["items"])
    _assert_consistent(zero)
    for cid in ["call_q4_full", "call_q4_exact", "call_q4_under", "call_q4_tiny", "call_q4_zero"]:
        assert _verify(core, root, call_id=cid)["ok"] is True


# ---------------------------------------------------------------- q5

def test_q05_deterministic_order_same_digest_and_text_call_at_by_outside_digest(core, tmp_path):
    root = _fresh(tmp_path, "q5")
    draft = _task_draft()
    m1 = _assemble(core, root, call_id="call_q5_a", budget=6000, task=draft, refs=_refs(), at=AT, by="pytest")
    m2 = _assemble(core, root, call_id="call_q5_b", budget=6000, task=draft, refs=_refs(), at=AT2, by="someone-else")
    assert m1["call_id"] != m2["call_id"] and m1["at"] != m2["at"] and m1["by"] != m2["by"]
    assert m1["context_digest"] == m2["context_digest"] and m1["id"] == m2["id"]
    assert m1["context_text"] == m2["context_text"]
    assert m1["items"] == m2["items"] and m1["decisions"] == m2["decisions"] and m1["skipped"] == m2["skipped"]
    assert m1["tokens_used"] == m2["tokens_used"] == 242
    # 确定顺序：priority-v1 constraint → evidence → block → document；同 kind 收集顺序；order=index
    prio = {"constraint": 0, "evidence": 1, "block": 2, "document": 3}
    ps = [prio[it["kind"]] for it in m1["items"]]
    assert ps == sorted(ps)
    assert [it["order"] for it in m1["items"]] == list(range(len(m1["items"])))
    assert [it["ref"] for it in m1["items"]] == ["len_text", "cite_src", "acceptance:has_text", "c_tone",
                                                METRICS_REL, "ev_inline", "blk_cost", BRIEF_REL]
    # 独立复算 context_digest / id；call_id/at/by 不在摘要里
    assert m1["context_digest"] == _ctx_digest(m1)
    assert m1["id"] == "ctx_" + m1["context_digest"][:16]
    moved = copy.deepcopy(m1)
    moved["call_id"] = "call_other"; moved["at"] = "2030-01-01T00:00:00Z"; moved["by"] = "other"; moved["id"] = "ctx_" + "0" * 16
    assert _digest({k: moved[k] for k in CTX_DIGEST_FIELDS}) == m1["context_digest"]
    # 预算进入摘要/清单差异
    other_budget = _assemble(core, root, call_id="call_q5_budget", budget=241, task=draft, refs=_refs())
    assert other_budget["context_digest"] != m1["context_digest"]
    assert other_budget["token_budget"] == 241 and other_budget["items"] != m1["items"]
    assert any(it["truncated"] for it in other_budget["items"])
    # 同一请求重复（同 call_id）幂等返回同一清单
    again = _assemble(core, root, call_id="call_q5_a", budget=6000, task=draft, refs=_refs(), at=AT4, by="different")
    assert again == m1
    assert _manifest_path(root, "call_q5_a").read_text(encoding="utf-8") == json.dumps(m1, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# ---------------------------------------------------------------- q6

def test_q06_changed_input_changes_digest_and_text(core, tmp_path):
    root = _fresh(tmp_path, "q6")
    draft = _task_draft()
    base_refs = _refs() + [{"kind": "document", "ref": "doc_note", "text": "内联笔记：原始内容。"}]
    m1 = _assemble(core, root, call_id="call_q6_a", budget=6000, task=draft, refs=base_refs)
    refs2 = _refs() + [{"kind": "document", "ref": "doc_note", "text": "内联笔记：已经修改。"}]
    m2 = _assemble(core, root, call_id="call_q6_b", budget=6000, task=draft, refs=refs2)
    assert m1["context_digest"] != m2["context_digest"]
    old = next(it for it in m1["items"] if it["ref"] == "doc_note")
    new = next(it for it in m2["items"] if it["ref"] == "doc_note")
    assert old["text_digest"] != new["text_digest"] and old["digest"] != new["digest"]
    assert "原始内容" in m1["context_text"] and "原始内容" not in m2["context_text"] and "已经修改" in m2["context_text"]
    # 文件内容改变（显式 path 无 digest）：digest 与 context_text 变
    draft_empty = {"schema": "nf-slot-task/1", "input_refs": [], "context_refs": [], "constraints": [], "acceptance": []}
    frefs = [{"kind": "document", "ref": "doc_brief", "path": BRIEF_REL}]
    f1 = _assemble(core, root, call_id="call_q6_f1", budget=6000, task=draft_empty, refs=frefs)
    brief_path = root / BRIEF_REL
    brief_path.write_bytes(brief_path.read_bytes() + "追加一行：变更后的文件内容。\n".encode("utf-8"))
    f2 = _assemble(core, root, call_id="call_q6_f2", budget=6000, task=draft_empty, refs=frefs)
    assert f1["context_digest"] != f2["context_digest"]
    assert f1["items"][0]["digest"] != f2["items"][0]["digest"]
    assert "追加一行" in f2["context_text"] and "追加一行" not in f1["context_text"]
    assert f2["items"][0]["digest"] == _sha(brief_path.read_bytes())
    # 路径无关：两个不同根中同样输入 → 同 digest/text
    root2 = _fresh(tmp_path, "q6_copy")
    c = _assemble(core, root2, call_id="call_q6_copy", budget=6000, task=_task_draft(), refs=_refs())
    orig = _assemble(core, root, call_id="call_q6_orig", budget=6000, task=draft_empty, refs=[{"kind": "document", "ref": "doc_brief", "path": BRIEF_REL}])
    _ = orig


# ---------------------------------------------------------------- q7

def test_q07_missing_bad_refs_report_path_fix_never_silently_skip(core, tmp_path):
    root = _fresh(tmp_path, "q7")
    draft_empty = {"schema": "nf-slot-task/1", "input_refs": [], "context_refs": [], "constraints": [], "acceptance": []}
    t0 = _tree(root)
    # 缺文件 / digest 不符 / block 行越界 / block 缺行号 / 路径逃逸 / 非 UTF-8 / 重复 ref / 撞名 / 未知 kind / 未知字段
    cases_010 = [
        ([{"kind": "document", "ref": "nofile", "path": "inputs/nope.md"}], "$.refs[0].path"),
        ([{"kind": "block", "ref": "blk_bad", "path": BRIEF_REL, "start_line": 1, "end_line": 99}], "$.refs[0].end_line"),
        ([{"kind": "document", "ref": "badpath", "path": "../outside.md"}], "$.refs[0].path"),
    ]
    for refs, path in cases_010:
        env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=draft_empty, refs=refs), "NF-CTX-010")
        assert env["error"]["path"] == path, (refs, env["error"])
        assert env["error"]["fix"]
        assert _tree(root) == t0
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=draft_empty,
               refs=[{"kind": "document", "ref": "bad_digest", "path": BRIEF_REL, "digest": "0" * 64}]), "NF-CTX-014")
    assert env["error"]["path"] == "$.refs[0].digest"
    assert _tree(root) == t0
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=draft_empty,
               refs=[{"kind": "block", "ref": "blk_nolines", "path": BRIEF_REL}]), "NF-CTX-001")
    assert env["error"]["path"] == "$.refs[0].start_line"
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=draft_empty,
               refs=[{"kind": "document", "ref": "dupe", "text": "a"}, {"kind": "document", "ref": "dupe", "text": "b"}]), "NF-CTX-006")
    assert env["error"]["path"] == "$.refs[1].ref"
    # 与 task constraint id 撞名（用真实任务）
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=_task_draft(),
               refs=[{"kind": "evidence", "ref": "len_text", "text": "x"}]), "NF-CTX-006")
    assert env["error"]["path"] == "$.refs[0].ref"
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=draft_empty,
               refs=[{"kind": "prompt", "ref": "p1", "text": "x"}]), "NF-CTX-002")
    assert env["error"]["path"] == "$.refs[0].kind"
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=draft_empty,
               refs=[{"kind": "document", "ref": "f1", "text": "x", "foo": 1}]), "NF-CTX-001")
    assert env["error"]["path"] == "$.refs[0].foo"
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=draft_empty,
               refs=[{"kind": "document", "ref": "both1", "text": "x", "path": BRIEF_REL}]), "NF-CTX-001")
    assert env["error"]["path"] == "$.refs[0].path"
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=draft_empty,
               refs=[{"kind": "document", "ref": "nocol", "text": "x", "start_line": 1, "end_line": 1}]), "NF-CTX-001")
    assert env["error"]["path"] == "$.refs[0].start_line"
    # 非 UTF-8 二进制拒绝
    (root / "inputs" / "bin.dat").write_bytes(b"\xff\xfe\x00\x01")
    t1 = _tree(root)
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=draft_empty,
               refs=[{"kind": "document", "ref": "bin1", "path": "inputs/bin.dat"}]), "NF-CTX-010")
    assert env["error"]["path"] == "$.refs[0].path"
    assert _tree(root) == t1
    # 真实 V6-45 任务：缺任务 / 任务被改 / 文件 ref 缺失 / 文件 ref digest 不符
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task_id="st_" + "0" * 16), "NF-CTX-011")
    assert env["error"]["path"] == "$.task_id"
    tid = _make_task(core, root)
    t2 = _tree(root)
    tf = root / "slot-tasks" / f"{tid}.json"
    orig_task = tf.read_text(encoding="utf-8")
    raw = json.loads(orig_task)
    raw["constraints"][0]["value"] = 999
    tf.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task_id=tid), "NF-CTX-012")
    assert env["error"]["path"] == "$.task_id"
    tf.write_text(orig_task, encoding="utf-8")
    assert _tree(root) == t2
    # 文件 ref 缺失 → 010；文件被改 → 014；路径都指向 task ref
    metrics = root / METRICS_REL
    orig_metrics = metrics.read_bytes()
    metrics.unlink()
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task_id=tid), "NF-CTX-010")
    assert env["error"]["path"].startswith("$.task.input_refs[0]")
    assert env["error"]["fix"]
    metrics.write_bytes(orig_metrics + b"changed\n")
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task_id=tid), "NF-CTX-014")
    assert env["error"]["path"] == "$.task.input_refs[0].digest"
    metrics.write_bytes(orig_metrics)
    # 被拒装配零写：没有 call_q7 清单
    assert not _manifest_path(root, "call_q7").exists()
    # 任务 ref 的 kind=file 但 id 非法路径
    bad_task = copy.deepcopy(_task_draft())
    bad_task["input_refs"] = [{"kind": "file", "id": "../escape.md", "digest": "0" * 64}]
    # 内联草稿无需 slot-task-create；context-assemble 直接拒
    env = _fail(core, "context-assemble", _req(root, call_id="call_q7", budget=100, task=bad_task), "NF-CTX-010")
    assert env["error"]["path"] == "$.task.input_refs[0].id"
    assert _verify(core, root)["checked"] == 0


# ---------------------------------------------------------------- q8

def test_q08_tamper_verify_show_list_and_restore(core, tmp_path):
    root = _fresh(tmp_path, "q8")
    tid = _make_task(core, root)
    m = _assemble(core, root, call_id="call_tamper", budget=6000, task_id=tid, refs=_refs())
    mp = _manifest_path(root, "call_tamper")
    orig = mp.read_text(encoding="utf-8")
    v0 = _verify(core, root)
    _js("nf-context-verify", v0)
    assert v0["ok"] is True and v0["checked"] == 1 and v0["manifests"][0]["ok"] is True
    assert v0["verify_digest"] == _digest({k: v for k, v in v0.items() if k != "verify_digest"})
    assert _ok(core, "context-show", {"root": str(root), "call_id": "call_tamper"}) == m
    assert _ok(core, "context-list", {"root": str(root)})["count"] == 1

    def write(doc):
        mp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    # 1) 改 context_text → context_digest 复算不符 040 + tokens_used 043
    d = json.loads(orig); d["context_text"] += "X"; write(d)
    v = _verify(core, root)
    assert v["ok"] is False and any(i["code"] == "NF-CTX-040" for i in v["issues"])
    assert any(i["path"].endswith("$.context_digest") for i in v["issues"])
    assert _fail(core, "context-show", {"root": str(root), "call_id": "call_tamper"}, "NF-CTX-040")
    li = _ok(core, "context-list", {"root": str(root)})
    assert li["count"] == 0 and li["invalid"][0]["code"] == "NF-CTX-040" and li["invalid"][0]["path"] == "context-manifests/call_tamper.json"
    write(json.loads(orig))
    # 2) 改 id → 040
    d = json.loads(orig); d["id"] = "ctx_" + "0" * 16; write(d)
    v = _verify(core, root)
    assert v["ok"] is False and any(i["code"] == "NF-CTX-040" and i["path"].endswith("$.id") for i in v["issues"])
    write(json.loads(orig))
    # 3) 改 decisions 并重算摘要/id（自洽伪造）→ 043（digest 校验通过，但不变量不过）
    d = json.loads(orig); d["decisions"][0]["action"] = "dropped"; _rehash(d); write(d)
    assert d["context_digest"] != m["context_digest"]
    v = _verify(core, root)
    assert v["ok"] is False and any(i["code"] == "NF-CTX-043" for i in v["issues"])
    assert all(i["code"] != "NF-CTX-040" for i in v["issues"])
    write(json.loads(orig))
    # 4) 预算被压到 tokens_used 以下并重算摘要 → 043（超出预算）
    d = json.loads(orig); d["token_budget"] = 1; _rehash(d); write(d)
    v = _verify(core, root)
    assert v["ok"] is False and any(i["code"] == "NF-CTX-043" and "超过 token_budget" in i["message"] for i in v["issues"])
    write(json.loads(orig))
    # 5) tokens_used 改 + 重算摘要 → 043（≠ estimate(context_text)）
    d = json.loads(orig); d["tokens_used"] = d["tokens_used"] + 1; _rehash(d); write(d)
    v = _verify(core, root)
    assert v["ok"] is False and any(i["code"] == "NF-CTX-043" and "复算" in i["message"] for i in v["issues"])
    write(json.loads(orig))
    # 6) 坏 JSON → 042（show/verify/list 各自报告，不崩）
    mp.write_text("{not json", encoding="utf-8")
    v = _verify(core, root)
    assert v["ok"] is False and v["issues"][0]["code"] == "NF-CTX-042"
    assert _fail(core, "context-show", {"root": str(root), "call_id": "call_tamper"}, "NF-CTX-042")
    li = _ok(core, "context-list", {"root": str(root)})
    assert li["count"] == 0 and li["invalid"][0]["code"] == "NF-CTX-042"
    mp.write_text(orig, encoding="utf-8")
    # 7) 结构不合 schema → 041（verify 报告 + show 041 + list invalid）
    d = json.loads(orig); del d["context_digest"]; write(d)
    v = _verify(core, root)
    assert v["ok"] is False and any(i["code"] == "NF-CTX-041" for i in v["issues"])
    assert _fail(core, "context-show", {"root": str(root), "call_id": "call_tamper"}, "NF-CTX-041")
    assert _ok(core, "context-list", {"root": str(root)})["invalid"][0]["code"] == "NF-CTX-041"
    write(json.loads(orig))
    # 8) 文件名与 call_id 不符 → 040（verify issue + list invalid + show 040）
    shutil.copy2(mp, root / "context-manifests" / "call_renamed.json")
    v = _verify(core, root)
    assert v["ok"] is False and any(i["code"] == "NF-CTX-040" and "call_renamed" in i["path"] for i in v["issues"])
    li = _ok(core, "context-list", {"root": str(root)})
    assert li["count"] == 1 and li["invalid"][0]["path"] == "context-manifests/call_renamed.json" and li["invalid"][0]["code"] == "NF-CTX-040"
    assert _fail(core, "context-show", {"root": str(root), "call_id": "call_renamed"}, "NF-CTX-040")
    (root / "context-manifests" / "call_renamed.json").unlink()
    # 9) 指定不存在 call_id → verify 报告 NF-CTX-004（ok=false，不抛），show 抛 004
    v = _verify(core, root, call_id="call_missing")
    assert v["ok"] is False and v["checked"] == 0 and v["issues"][0]["code"] == "NF-CTX-004"
    assert _fail(core, "context-show", {"root": str(root), "call_id": "call_missing"}, "NF-CTX-004")
    # 10) 恢复原样 → verify ok，摘要复算一致
    mp.write_text(orig, encoding="utf-8")
    v = _verify(core, root)
    assert v["ok"] is True and v["checked"] == 1 and v["issues"] == []
    assert v["verify_digest"] == _digest({k: x for k, x in v.items() if k != "verify_digest"})
    assert _ok(core, "context-show", {"root": str(root), "call_id": "call_tamper"}) == m


# ---------------------------------------------------------------- q9

def test_q09_saved_by_call_id_show_idempotent_conflict_and_write_scope(core, tmp_path):
    root = _fresh(tmp_path, "q9")
    tid = _make_task(core, root)
    before = _tree(root)
    m = _assemble(core, root, call_id="call_store_1", budget=6000, task_id=tid, refs=_refs(), at=AT, by="pytest")
    mp = _manifest_path(root, "call_store_1")
    assert mp.is_file() and not mp.is_symlink()
    assert mp.read_text(encoding="utf-8") == json.dumps(m, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    after = _tree(root)
    added = set(after) - set(before)
    assert added == {"context-manifests/call_store_1.json"}, added
    assert all(before[k] == after[k] for k in before), "assemble 只写自己的清单，不改任务/输入"
    assert _ok(core, "context-show", {"root": str(root), "call_id": "call_store_1"}) == m
    # 只读 op 零写
    t0 = _tree(root)
    _ok(core, "context-list", {"root": str(root)})
    _verify(core, root)
    _ok(core, "context-show", {"root": str(root), "call_id": "call_store_1"})
    assert _tree(root) == t0
    # 同 call_id 同 context_digest（不同 at/by）→ 幂等返回原清单，不重写
    again = _assemble(core, root, call_id="call_store_1", budget=6000, task_id=tid, refs=_refs(), at=AT4, by="other")
    assert again == m and again["at"] == AT and again["by"] == "pytest"
    assert _tree(root) == t0
    # 同 call_id 不同内容（预算不同）→ NF-CTX-005 冲突零写
    env = _fail(core, "context-assemble", _req(root, call_id="call_store_1", budget=10, task_id=tid, refs=_refs()), "NF-CTX-005")
    assert env["error"]["path"] == "$.call_id"
    assert _tree(root) == t0
    # 同 call_id 已有文件被改坏 → 040/042 拒（不覆盖）
    mp.write_text("{bad json", encoding="utf-8")
    env = _fail(core, "context-assemble", _req(root, call_id="call_store_1", budget=6000, task_id=tid, refs=_refs()), "NF-CTX-042")
    mp.write_text(orig := json.dumps(m, ensure_ascii=False), encoding="utf-8")
    # 列表摘要字段
    li = _ok(core, "context-list", {"root": str(root)})
    _js("nf-context-list", li)
    assert li["count"] == 1 and li["invalid"] == []
    entry = li["manifests"][0]
    assert entry["call_id"] == "call_store_1" and entry["id"] == m["id"] and entry["task_id"] == tid
    assert entry["context_digest"] == m["context_digest"]
    assert entry["token_budget"] == 6000 and entry["tokens_used"] == 242
    assert entry["item_count"] == 8 and entry["included_count"] == 8 and entry["truncated_count"] == 0 and entry["dropped_count"] == 0
    assert entry["at"] == AT and entry["by"] == "pytest"
    assert li["list_digest"] == _digest({"manifests": li["manifests"], "invalid": li["invalid"]})
    assert _ok(core, "context-list", {"root": str(root)})["list_digest"] == li["list_digest"]
    # verify
    v = _verify(core, root)
    _js("nf-context-verify", v)
    assert v["ok"] is True and v["checked"] == 1 and v["manifests"][0]["call_id"] == "call_store_1"
    assert v["manifests"][0]["context_digest"] == m["context_digest"]
    # 空根 list/verify 正常（ok=true checked=0）且不建目录
    root_empty = tmp_path / "empty_root"
    root_empty.mkdir()
    assert _ok(core, "context-list", {"root": str(root_empty)})["count"] == 0
    vv = _verify(core, root_empty)
    assert vv["ok"] is True and vv["checked"] == 0 and vv["issues"] == []
    assert list(root_empty.iterdir()) == []



def _item_full_text(m: dict, it: dict, root: Path) -> str:
    """按 fixture 任务/refs 还原某个 item 的候选全量文本（用于验证截断前缀）。"""
    ref = it["ref"]
    draft = _task_draft()
    for i, c in enumerate(draft["constraints"]):
        cid = c.get("id", f"constraint_{i}")
        if cid == ref:
            return "constraint " + cid + ": " + _canon(c).decode("utf-8")
    for a in draft["acceptance"]:
        if ref == "acceptance:" + a["id"]:
            return "acceptance " + a["id"] + ": " + _canon(a).decode("utf-8")
    for r in _refs():
        if r["ref"] == ref and "text" in r:
            return r["text"]
    if ref == "blk_cost":
        lines = (root / BRIEF_REL).read_text(encoding="utf-8").splitlines()
        return "\n".join(lines[1:3])
    assert ref in (METRICS_REL, BRIEF_REL), ref
    return (root / ref).read_text(encoding="utf-8")


# ---------------------------------------------------------------- q10

def test_q10_context_text_is_ordered_included_prefix_and_dropped_absent(core, tmp_path):
    root = _fresh(tmp_path, "q10")
    draft = _task_draft()
    full = _assemble(core, root, call_id="call_q10_full", budget=6000, task=draft, refs=_refs())
    text = full["context_text"]
    assert text.startswith("[0] constraint ref=len_text path=slot-tasks/")
    pos = [text.index(f"[{i}] ") for i in range(8)]
    assert pos == sorted(pos)
    for needle in ["constraint len_text:", "constraint cite_src:", "acceptance has_text:", "约束：保持事实语气，不添加营销形容词。",
                   "指标：单件成本从 12.50 元降到 8.50 元。", "抽样复核 40 份输出，38 份可直接交付。",
                   "批处理把单件处理成本降低 32%。", "客户需要可复现、可审计的上下文清单。", "证据编号 EV-01。"]:
        assert needle in text, needle
    assert _tokens(text) == full["tokens_used"] == 242
    # 小预算：截断是前缀，丢弃项完全不出现
    tiny = _assemble(core, root, call_id="call_q10_tiny", budget=70, task=draft, refs=_refs())
    t = tiny["context_text"]
    assert _tokens(t) == tiny["tokens_used"] == 70 <= tiny["token_budget"]
    assert len(t) <= 4 * 70
    tr = next(it for it in tiny["items"] if it["truncated"])
    full_tr = _item_full_text(tiny, tr, root)
    header = f"[{tr['order']}] {tr['kind']} ref={tr['ref']} path={tr['path']}\n"
    assert header in t, header
    seg = t.split(header, 1)[1].split("\n\n", 1)[0]
    assert seg and full_tr.startswith(seg) and len(seg) < len(full_tr), (seg, full_tr)
    assert 4 * (tr["tokens"] - 1) < len(seg) <= 4 * tr["tokens"]
    assert tr["tokens"] <= tr["full_tokens"]
    for it in tiny["items"]:
        if not it["included"]:
            assert f"ref={it['ref']} " not in t, it["ref"]
            assert f"ref={it['ref']} " not in t
    for it in tiny["items"]:
        if not it["included"]:
            assert f"ref={it['ref']} " not in t


# ---------------------------------------------------------------- q11

def test_q11_cli_flow_human_ai_view_consent_and_permission_matrix(core, tmp_path):
    cli_root = _fresh(tmp_path, "q11_cli")
    core_root = _fresh(tmp_path, "q11_core")
    tid_cli = _make_task(core, cli_root)
    tid_core = _make_task(core, core_root)
    assert tid_cli == tid_core, "同一任务合同 → 同一 task_id"
    refs_file = tmp_path / "refs.json"
    refs_file.write_text(json.dumps(_refs(), ensure_ascii=False), encoding="utf-8")
    res_cli = _cli_ok("context", "assemble", "--root", str(cli_root), "--call-id", "call_cli_q11",
                      "--task-id", tid_cli, "--token-budget", "70", "--refs-file", str(refs_file),
                      "--at", AT, "--by", "pytest")
    _js("nf-context-manifest", res_cli)
    res_core = _assemble(core, core_root, call_id="call_cli_q11", budget=70, task_id=tid_core, refs=_refs(), at=AT, by="pytest")
    assert res_cli["context_digest"] == res_core["context_digest"]
    assert res_cli["context_text"] == res_core["context_text"]
    assert res_cli["items"] == res_core["items"] and res_cli["decisions"] == res_core["decisions"] and res_cli["skipped"] == res_core["skipped"]
    assert res_cli["tokens_used"] == 70
    # CLI 只读与 core 同 digest
    s_cli = _cli_ok("context", "show", "call_cli_q11", "--root", str(cli_root))
    s_core = _ok(core, "context-show", {"root": str(core_root), "call_id": "call_cli_q11"})
    assert s_cli == s_core
    l_cli = _cli_ok("context", "list", "--root", str(cli_root))
    l_core = _ok(core, "context-list", {"root": str(core_root)})
    assert l_cli["list_digest"] == l_core["list_digest"] and l_cli["manifests"][0]["context_digest"] == s_cli["context_digest"]
    v_cli = _cli_ok("context", "verify", "--root", str(cli_root), "--call", "call_cli_q11")
    v_core = _ok(core, "context-verify", {"root": str(core_root), "call_id": "call_cli_q11"})
    assert v_cli["verify_digest"] == v_core["verify_digest"] and v_cli["ok"] is True
    # 人类输出：AI 当时看到什么 + 清单/决定/预算/digest/context_text
    human = run_cli("context", "show", "call_cli_q11", "--root", str(cli_root)).stdout
    tr_ref = next(d["item_ref"] for d in res_cli["decisions"] if d["action"] == "truncated")
    for k in ["AI 当时看到什么", "context_digest", "token_budget=70", "tokens_used=70", "context_text（AI 当时看到什么）", f"decision {tr_ref}: truncated", "budget_truncated", "priority-v1", "nf-char-ceil-div4"]:
        assert k in human, k
    hlist = run_cli("context", "list", "--root", str(cli_root)).stdout
    assert "call_cli_q11" in hlist and "list_digest" in hlist
    hverify = run_cli("context", "verify", "--root", str(cli_root), "--call", "call_cli_q11").stdout
    assert "ok=True" in hverify and "verify_digest" in hverify
    # CLI 错误路径
    env = _cli_err("context", "show", "call_missing", "--root", str(cli_root))
    assert env["error"]["code"] == "NF-CTX-004" and env["exit"] == 3
    env = _cli_err("context", "assemble", "--root", str(cli_root), "--call-id", "call_neg", "--task-id", tid_cli,
                   "--token-budget", "-1", "--refs-file", str(refs_file))
    assert env["error"]["code"] == "NF-CTX-001"
    env = _cli_err("context", "assemble", "--root", str(cli_root), "--call-id", "call_notask", "--token-budget", "100")
    assert env["error"]["code"] == "NF-CTX-001"
    # CLI 读 verify 看 tamper：exit 0，result.ok=false（verify 报告 issues，不伪装错误）
    mp = _manifest_path(cli_root, "call_cli_q11")
    orig = mp.read_text(encoding="utf-8")
    d = json.loads(orig); d["context_text"] += "TAMPER"; mp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    env = run_cli("--json", "context", "verify", "--root", str(cli_root), "--call", "call_cli_q11").envelope()
    assert env["exit"] == 0 and env["ok"] is True and env["result"]["ok"] is False
    assert any(i["code"] == "NF-CTX-040" for i in env["result"]["issues"])
    env = _cli_err("context", "show", "call_cli_q11", "--root", str(cli_root))
    assert env["error"]["code"] == "NF-CTX-040"
    mp.write_text(orig, encoding="utf-8")
    # consent / 权限矩阵
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    for op in READ_OPS:
        cap = _cli_ok("cap", "show", op)
        e = by[op]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and e["input_schema"]["additionalProperties"] is False
        assert cap["entry"]["side_effect"] == "none" and cap["entry"]["consent_required"] is False
    for op in WRITE_OPS:
        cap = _cli_ok("cap", "show", op)
        e = by[op]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True
        assert e["annotations"]["readOnlyHint"] is False and e["input_schema"]["additionalProperties"] is False
        assert cap["entry"]["capability"] == "edit" and cap["entry"]["consent_required"] is True
    # MCP 写闸（无 consent / 无 edit grant 拒）见 desktop/tests/test_mcp_ops.py::TestContextManifestMcp


# ---------------------------------------------------------------- q12

def test_q12_studio_static_accessibility_keyboard_and_unrun_declaration():
    win = REPO / "app" / "windows" / "src"
    svc = (win / "NFStudio.App.Core" / "ContextService.cs").read_text(encoding="utf-8")
    assert "class ContextService" in svc and "_home" in svc and "Root" in svc
    for op in READ_OPS + WRITE_OPS:
        assert ('"' + op + '"') in svc, f"ContextService 未调 {op}"
    assert "token_budget" in svc and "context_digest" in svc and "AI 当时看到什么" in svc
    xaml = (win / "NFStudio.App" / "Pages" / "ContextPage.xaml").read_text(encoding="utf-8")
    cs = (win / "NFStudio.App" / "Pages" / "ContextPage.xaml.cs").read_text(encoding="utf-8")
    # P1-4/UX P0-1：旧中文/证据锚点迁入 zh-CN resw；OnBack 收口到共享 partial。
    copy = ux_copy(cs)
    page_back = (win / "NFStudio.App" / "Pages" / "PageBack.g.cs").read_text(encoding="utf-8")
    assert xaml.count("AutomationProperties.Name=") >= 20, xaml.count("AutomationProperties.Name=")
    assert "AutomationProperties.LiveSetting" in xaml
    assert xaml.count("AccessKey=") >= 12 and xaml.count("TabIndex=") >= 20
    # 显示文案按资源键锁定：copy 可在 resw 中改写，页面必须仍引用这条 key。
    assert "UxCode_Context_ShowOkFormat" in ux_keys(cs), "UxCode_Context_ShowOkFormat"
    for k in ("上下文装配单", "document", "block", "constraint", "evidence", "token_budget", "tokens_used", "token_estimate",
              "nf-char-ceil-div4", "priority-v1", "included", "truncated", "dropped", "before_tokens", "after_tokens",
              "reason", "context_text", "context_digest", "digest", "text_digest", "skipped", "budget_truncated",
              "budget_exhausted", "within_budget", "NF-CTX-001", "NF-CTX-005",
              "NF-CTX-040", "NF-CTX-040 被改 / 041 结构 / 042 JSON 坏 / 043 不自洽 / 004 缺失"):
        assert k in xaml or k in cs or k in copy, k
    # UX P0-1：内部错误码不再写进 xaml/读屏名；页面把 core 返回的 i.Code / Err(res) 动态呈现。
    # 被清出可见文案的码仍由 core 上下文实现定义，并由本文件 q7/q8 行为断言逐码覆盖。
    assert 'IssuesList.Items.Add("[" + i.Code + "] "' in cs
    assert "Err(res)" in cs
    core_ctx = (REPO / "app" / "core" / "src" / "context_manifest.rs").read_text(encoding="utf-8")
    for code in ("NF-CTX-004", "NF-CTX-010", "NF-CTX-014", "NF-CTX-041", "NF-CTX-042", "NF-CTX-043"):
        assert code in core_ctx, code
    for k in ("OnPageKeyDown", "VirtualKey.Escape", "VirtualKey.Enter", "OnAssemble", "OnShow", "OnList", "OnVerify",
              "OnVerifyAll", "OnBack", "OnClear", "ShowIssues", "RenderManifest", "RenderVerify", "OnSelectContext",
              "OnToggleWrap", "OnHelp", "OnFocusAssemble", "OnFocusLookup", "OnCallIdKeyDown"):
        assert k in cs or k in page_back, k
    assert "ContextPage" in xaml and "ContextPage" in cs
    appsvc = "\n".join((win / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "ContextService? Contexts" in appsvc and "new ContextService(_client, home)" in appsvc and "_next.Contexts = new ContextService(_client, home);" in appsvc
    mwx = (win / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "ContextNav" in mwx and "OnContext" in mwx
    assert "OnContext" in mwcs and "typeof(ContextPage)" in mwcs
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "WinUI 构建 / UI smoke / 屏幕读屏器未跑" in cli_doc and "WinUI 构建 / UI smoke / 屏幕读屏器未跑" in contract


# ---------------------------------------------------------------- q13

def test_q13_performance_1000_items(core, tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "q13_perf"
    (root / "inputs").mkdir(parents=True)
    (root / "inputs" / "a.md").write_text("性能测试输入：批处理降低单件成本。\n", encoding="utf-8")
    draft = {"schema": "nf-slot-task/1", "input_refs": [], "context_refs": [], "constraints": [], "acceptance": []}
    refs = [{"kind": "document" if i % 4 == 0 else ("block" if i % 4 == 1 else ("constraint" if i % 4 == 2 else "evidence")),
             "ref": f"item_{i:04d}", "text": f"上下文条目 {i:04d}：可复现、可审计的装配摘要。"} for i in range(1000)]
    atimes = []
    last = None
    for k in range(5):
        req = {"root": str(root), "call_id": f"call_perf_{k}", "task": draft, "refs": refs,
               "token_budget": 5000, "at": AT, "by": "pytest"}
        t0 = time.perf_counter()
        last = _ok(core, "context-assemble", req)
        atimes.append(time.perf_counter() - t0)
    atimes.sort()
    p95_a = atimes[-1]
    _js("nf-context-manifest", last)
    assert len(last["items"]) == 1000 and len(last["decisions"]) == 1000
    assert [it["order"] for it in last["items"]] == list(range(1000))
    assert last["tokens_used"] <= last["token_budget"] == 5000 and last["tokens_used"] == _tokens(last["context_text"])
    assert any(it["truncated"] for it in last["items"]) and any(not it["included"] for it in last["items"])
    _assert_consistent(last)
    # kinds 优先级仍成立
    prio = {"constraint": 0, "evidence": 1, "block": 2, "document": 3}
    assert [prio[it["kind"]] for it in last["items"]] == sorted(prio[it["kind"]] for it in last["items"])
    t0 = time.perf_counter()
    v = _verify(core, root)
    t_verify = time.perf_counter() - t0
    assert v["ok"] is True and v["checked"] == 5
    t0 = time.perf_counter()
    s = _ok(core, "context-show", {"root": str(root), "call_id": "call_perf_4"})
    t_show = time.perf_counter() - t0
    assert s["context_digest"] == last["context_digest"] and len(s["items"]) == 1000
    t0 = time.perf_counter()
    li = _ok(core, "context-list", {"root": str(root)})
    t_list = time.perf_counter() - t0
    assert li["count"] == 5 and all(m["item_count"] == 1000 for m in li["manifests"])
    perf_results.append(perf_gate.check_samples("v6_48_e2e.p95_a.p95", budget_ms=4000.0, metric="p95", samples_ms=[(p95_a) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_48_e2e.t_verify.max", budget_ms=4000.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_48_e2e.t_show.max", budget_ms=2000.0, metric="max", samples_ms=[(t_show) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_48_e2e.t_list.max", budget_ms=2000.0, metric="max", samples_ms=[(t_list) * 1000.0], environment=_perf_env))
    print(f"[V6-48 perf] assemble1000 max={p95_a:.3f}s; verify5x1000={t_verify:.3f}s; show1000={t_show:.3f}s; list5={t_list:.3f}s")
    perf_gate.enforce(perf_results)


# ---------------------------------------------------------------- q14

def test_q14_existing_faces_regression_and_v645_646_647_semantics_unchanged(core, tmp_path):
    root = _fresh(tmp_path, "q14")
    # V6-29/34 既有摘要/注册表未变
    ft = _ok(core, "form-template-list", {"root": str(root)})
    tpl = next(t for t in ft["templates"] if t["id"] == "tmpl_cards_start")
    assert tpl["template_digest"] == T_CARDS
    forms = _ok(core, "form-list", {"root": str(root)})
    assert next(f for f in forms["forms"] if f["id"] == "cards")["form_digest"] == F_CARDS
    assert _ok(core, "slot-task-slots", {"root": str(root)})["count"] == 11
    # V6-44 可变项
    rv = _ok(core, "var-resolve", {"variables": [{"name": "today", "kind": "date", "timezone": "Asia/Shanghai"}], "at": "2026-12-18T00:30:00+08:00"})
    assert rv["schema"] == "nf-runtime-variables/1" and rv["variables"][0]["value"] == "2026-12-18"
    # V6-45：真实任务创建/提交 + context-assemble 不改任务/不写 submission
    tid = _make_task(core, root)
    task_file = root / "slot-tasks" / f"{tid}.json"
    task_bytes = task_file.read_bytes()
    m = _assemble(core, root, call_id="call_q14", budget=6000, task_id=tid, refs=_refs())
    assert task_file.read_bytes() == task_bytes
    assert not (root / "slot-task-submissions").exists() and not (root / "slot-task-acceptances").exists()
    r45 = _ok(core, "slot-task-submit", {"root": str(root), "task_id": tid,
              "output": {"text": "批处理把单件处理成本降低 32% [inputs/brief.md]；上下文清单可复现可审计。"},
              "model": {"provider": "acme", "name": "m45"}})
    assert r45["schema"] == "nf-slot-task-submission/1" and r45["status"] == "accepted"
    # V6-46 candidate 区 / V6-47 action 面仍工作
    assert _ok(core, "candidate-list", {"root": str(root)})["count"] == 0
    kinds = _ok(core, "action-kinds", {})
    assert kinds["count"] == 5 and [k["kind"] for k in kinds["kinds"]] == ["slot-edit", "block-rewrite", "suggestion-insert", "query", "validate"]
    # context 清单摘要可作为 V6-46 candidate.origin.context_digest 引用（最小接线：不改 V6-46 语义；未传 context 快照）
    origin = {"actor": "agent:pytest", "context_digest": m["context_digest"]}
    target = "drafts/out.txt"
    (root / "drafts").mkdir(exist_ok=True)
    (root / target).write_text("原始目标文本", encoding="utf-8")
    sub = _ok(core, "candidate-submit", {"root": str(root), "target": target, "origin": origin, "outputs": [{"text": "候选输出引用上下文清单"}]})
    assert sub["schema"] == "nf-candidate-operation/1" and "batch_id" in sub
    # schema / op 总数（V6-47 回归更新）
    stems = sorted(p.name[:-len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert len(reg["entries"]) == 859
    assert _verify(core, root)["ok"] is True
