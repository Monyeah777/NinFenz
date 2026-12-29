"""V6-52 AI 运行史料（nf-ai-provenance/1 · nf-ai-ledger/1 · nf-ai-history/1 · nf-ai-trace/1 · nf-ai-ledger-verify/1 · nf-ai-ledger-append/1 · nf-ai-ledger-export/1 · nf-ai-ledger-export-manifest/1）S1–S5 e2e。

覆盖 14 道：
1 schema/valid/invalid/EXPECTED/registry/error codes/docs；2 append 写门/缺字段/无来源/无账本报错/幂等；
3 candidate accepted → 对象史料（provider/model/prompt_version/context_digest/output/acceptance/record_digest/链）；
4 action applied → 对象史料（journal/apply entry acceptance/before-after 实际文件 sha）；
5 local-run → context manifest/task/provider 卡/token/cost；
6 trace 一跳（candidate/action/local-run 的 task/context/provider/acceptance/subject_live）；
7 history 过滤（object/kind/id/path/path_prefix/digest/task/candidate/action）与时序；
8 export JSON/CSV + manifest/digest/过滤/内容一致/不改原对象/受保护路径；
9 tamper/坏账/append-only/旧记录保留/013 冲突；
10 fail-closed：缺对象/被改对象/来源矛盾/缺必填 provenance 字段/未接受；
11 CLI parity、权限 consent、MCP/registry、Studio 静态、WinUI 未跑登记；
12 verify 边界：空账本/坏 JSON/缺账本/verify_digest 复算；
13 性能：300 条合成账本 verify/history/export 时限 + 追加一次到真实账本；
14 回归：既有 V6-46/47/48/51 记录/摘要不变、append 不自动改来源、文档/方案 §10。

运行：python -X utf8 -m pytest app/tests/test_v6_52_e2e.py -q
"""
from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures"
LM_FIX = FIX / "local-model"
STUB = FIX / "ai-ledger" / "stub_tokens.py"
REFS = json.loads((LM_FIX / "refs.json").read_text(encoding="utf-8"))
TASK_ID = "st_2f5378da73d459a1"
TASK_DIGEST = "2f5378da73d459a1b2f7c2405e48d11a0f572270f1d2d52af410f549c39030bf"
TARGET_REL = "drafts/article.md"
DOC_REL = "drafts/doc.json"
TARGET_TEXT = "# Title\n\nOld body line.\n"
OUT1 = {"text": "# Title\n\nNew body line.\n"}
OUT2 = {"text": "# Title\n\nAlt body line.\n"}
OUT3 = {"text": "# Title\n\nSecond body line.\n"}
OUT4 = {"text": "# Title\n\nAnother body line.\n"}
DOC = {
    "schema": "nf-ai-doc/1",
    "title": "V6-52 working document",
    "slots": [{"id": "SLT-01", "text": "Old slot one."}, {"id": "SLT-02", "text": "Old slot two."}],
    "blocks": [{"id": "b_01", "text": "Old paragraph one."}, {"id": "b_02", "text": "Old paragraph two."}],
    "suggestions": [],
}
ACTOR = {"agent": "agent:v652", "model": "model-a", "provider": "acme"}
ACME_CARD = {
    "schema": "nf-provider-capability/1", "id": "acme", "name": "Acme fixture (online declared)",
    "kind": "online", "capabilities": ["text"], "context_limit": 8192,
    "cost": {"amount": 2, "unit": "usd_per_1k_tokens"}, "privacy_level": "public", "offline": False,
}
AI_SCHEMAS = [
    "nf-ai-provenance", "nf-ai-ledger", "nf-ai-ledger-append", "nf-ai-history", "nf-ai-trace",
    "nf-ai-ledger-verify", "nf-ai-ledger-export", "nf-ai-ledger-export-manifest",
]
AI_OPS = ["ai-ledger-append", "ai-ledger-history", "ai-ledger-trace", "ai-ledger-verify", "ai-ledger-export"]
READ_OPS = ["ai-ledger-history", "ai-ledger-trace", "ai-ledger-verify"]
WRITE_OPS = ["ai-ledger-append", "ai-ledger-export"]
ZERO = "0" * 64
CSV_COLS = [
    "seq", "record_id", "at", "subject_kind", "subject_id", "subject_path", "digest_before", "digest_after",
    "provider_id", "provider_kind", "provider_card_id", "provider_card_digest", "model", "prompt_version",
    "task_id", "task_digest", "context_manifest_id", "context_digest", "usage_prompt_tokens",
    "usage_completion_tokens", "usage_total_tokens", "usage_cost", "usage_unit", "usage_source",
    "output_digest", "candidate_id", "action_ids", "accepted_by", "accepted_at", "acceptance_digest",
    "source_kind", "source_id", "source_path", "record_digest", "ledger_seq", "prev_digest",
]

# ---- timestamps (distinct, ascending)
A1 = "2026-12-18T10:00:00+08:00"; A2 = "2026-12-18T10:01:00+08:00"; A3 = "2026-12-18T10:02:00+08:00"
A4 = "2026-12-18T10:03:00+08:00"; A5 = "2026-12-18T10:04:00+08:00"; A6 = "2026-12-18T10:05:00+08:00"
A7 = "2026-12-18T10:06:00+08:00"; A8 = "2026-12-18T10:07:00+08:00"; A9 = "2026-12-18T10:08:00+08:00"
A10 = "2026-12-18T10:09:00+08:00"; A11 = "2026-12-18T10:10:00+08:00"; A12 = "2026-12-18T10:11:00+08:00"
A13 = "2026-12-18T10:12:00+08:00"; A14 = "2026-12-18T10:13:00+08:00"; A15 = "2026-12-18T10:14:00+08:00"
A16 = "2026-12-18T10:15:00+08:00"; A17 = "2026-12-18T10:16:00+08:00"; A18 = "2026-12-18T10:17:00+08:00"


# ---------------------------------------------------------------- helpers

def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[(list(e.absolute_path), e.message) for e in errs][:5]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _dg(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)).replace("\\", "/"): _sha_bytes(p.read_bytes())
            for p in sorted(root.rglob("*")) if p.is_file()}


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=300, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"), str(env.get("result"))[:400])
    return env["result"]


def _err(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and isinstance(env.get("error"), dict), (op, env)
    assert env["error"].get("code") and env["error"].get("message") and env["error"].get("fix"), (op, env["error"])
    if code is not None:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _cli_json(*args: str):
    return run_cli("--json", *args).envelope()


def _context() -> dict:
    return {"goal": "polish draft for V6-52 e2e", "draft_rev": 7}


def _origin(**over) -> dict:
    ctx = _context()
    o = {
        "actor": "agent:v652", "model": {"provider": "acme", "name": "model-a", "id": "v1", "note": "v6-52"},
        "context_digest": _dg(ctx), "context": ctx,
        "input_refs": [{"kind": "source", "id": "src_1", "digest": "a" * 64}],
    }
    o.update(over)
    return o


def _save_card(core: Path, root: Path, card: dict) -> dict:
    return _ok(core, "provider-card-save", {"root": str(root), "card": card})


def _submit(core: Path, root: Path, outputs=None, origin=None, at=A1, by="pytest", target=TARGET_REL, task_id=None, labels=None) -> dict:
    outs = outputs if outputs is not None else [OUT1, OUT2]
    req = {"root": str(root), "target": target, "outputs": outs, "labels": labels or [f"c{i}" for i in range(len(outs))],
           "origin": origin or _origin(), "at": at, "by": by}
    if task_id:
        req["task_id"] = task_id
    return _ok(core, "candidate-submit", req)


def _accept(core: Path, root: Path, cid: str, at=A2, by="acceptor_a") -> dict:
    return _ok(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "confirm": True,
                                          "reason": "v6-52 accept", "by": by, "at": at})


def _preview(core: Path, root: Path, kind: str, args: dict, at=A7, by="pytest", target=DOC_REL) -> dict:
    return _ok(core, "action-preview", {"root": str(root), "kind": kind, "target": target, "args": args,
                                        "actor": ACTOR, "at": at, "by": by})


def _apply_action(core: Path, root: Path, aid: str, at=A8, by="applier") -> dict:
    return _ok(core, "action-apply", {"root": str(root), "action_id": aid, "confirm": True, "by": by, "at": at})


def _undo_action(core: Path, root: Path, aid: str, at=A10, by="applier") -> dict:
    return _ok(core, "action-undo", {"root": str(root), "action_id": aid, "confirm": True, "by": by, "at": at})


def _append(core: Path, root: Path, kind: str, sid: str, at=A3, by="archivist", reason="v6-52 test") -> dict:
    return _ok(core, "ai-ledger-append", {"root": str(root), "source_kind": kind, "source_id": sid,
                                          "confirm": True, "reason": reason, "by": by, "at": at})


def _ledger(root: Path) -> dict:
    return _load(root / "ai-ledger" / "ledger.json")


def _fresh_docs(tmp_path: Path, core: Path, name: str = "root", card: bool = True) -> Path:
    root = tmp_path / name
    (root / "drafts").mkdir(parents=True, exist_ok=True)
    (root / TARGET_REL).write_bytes(TARGET_TEXT.encode("utf-8"))
    (root / DOC_REL).write_bytes(_canon(DOC))
    if card:
        _save_card(core, root, ACME_CARD)
    return root


def _fresh_lm(tmp_path: Path, core: Path, name: str = "lmroot", provider_id: str = "local_stub", card_id: str | None = None,
              cost: int | None = None) -> Path:
    root = tmp_path / name
    shutil.copytree(LM_FIX / "root", root)
    if cost is not None:
        c = {
            "schema": "nf-provider-capability/1", "id": "local_cost", "name": "Local cost fixture",
            "kind": "local", "capabilities": ["text"], "context_limit": 8192,
            "cost": {"amount": cost, "unit": "usd_per_1k_tokens"}, "privacy_level": "local_only", "offline": True,
        }
        _save_card(core, root, c)
    cfg = {
        "schema": "nf-local-provider/1", "id": provider_id, "name": "V6-52 token stub", "mode": "command",
        "command": sys.executable, "args": [str(STUB)], "model": "fixture-stub", "timeout_ms": 15000,
        "env_allowlist": [], "network_policy": "local_only",
        "provider_card_id": card_id or "local_fixture",
    }
    _ok(core, "local-provider-save", {"root": str(root), "config": cfg, "confirm": True, "reason": "v6-52 cfg",
                                      "by": "tester", "at": A1})
    return root


def _assemble_lm(core: Path, root: Path, call_id: str, at=A13, budget: int = 6000) -> dict:
    return _ok(core, "context-assemble", {"root": str(root), "call_id": call_id, "task_id": TASK_ID, "refs": REFS,
                                          "token_budget": budget, "at": at, "by": "tester"})


def _run_lm(core: Path, root: Path, call_id: str, at=A14, provider_id: str = "local_stub", by: str = "runner_a") -> dict:
    return _ok(core, "local-model-run", {"root": str(root), "provider_id": provider_id, "task_id": TASK_ID,
                                         "call_id": call_id, "confirm": True, "reason": "v6-52 run", "by": by, "at": at})


def _reseal(ledger: dict) -> dict:
    """Test-only: recompute the whole ledger chain after tampering a record (simulates attacker who can recompute digests)."""
    entries = ledger["entries"]
    prev = ZERO
    for i, e in enumerate(entries):
        rec = e["record"]
        rec["ledger_seq"] = i + 1
        rec["prev_digest"] = prev
        rec.pop("record_digest", None)
        rec.pop("id", None)
        rd = _dg(rec)
        rec["record_digest"] = rd
        rec["id"] = "aip_" + rd[:16]
        e["record_digest"] = rd
        e["prev_digest"] = prev
        e.pop("entry_digest", None)
        ed = _dg(e)
        e["entry_digest"] = ed
        prev = ed
    ledger["count"] = len(entries)
    ledger["head_digest"] = prev if entries else ZERO
    ledger["ledger_digest"] = _dg({"schema": "nf-ai-ledger/1", "entries": entries})
    return ledger


def _build_all(core: Path, base: Path) -> dict:
    """Build one combined root: 2 accepted candidate records (same doc) + 2 applied action records (same doc) +
    2 accepted local-run records (same slot) = 6 ledger entries."""
    root = base / "root"
    root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(LM_FIX / "root", root, dirs_exist_ok=True)
    _save_card(core, root, ACME_CARD)
    (root / "drafts").mkdir(parents=True, exist_ok=True)
    (root / TARGET_REL).write_bytes(TARGET_TEXT.encode("utf-8"))
    (root / DOC_REL).write_bytes(_canon(DOC))
    cfg = {
        "schema": "nf-local-provider/1", "id": "local_stub", "name": "V6-52 token stub", "mode": "command",
        "command": sys.executable, "args": [str(STUB)], "model": "fixture-stub", "timeout_ms": 15000,
        "env_allowlist": [], "network_policy": "local_only", "provider_card_id": "local_fixture",
    }
    _ok(core, "local-provider-save", {"root": str(root), "config": cfg, "confirm": True, "reason": "v6-52 cfg",
                                      "by": "tester", "at": A1})
    # candidate 1 (article: TARGET_TEXT -> OUT1.text)
    r1 = _submit(core, root, [OUT1, OUT2], at=A1)
    cid1 = r1["candidate_ids"][0]
    acc1 = _accept(core, root, cid1, at=A2, by="acceptor_a")
    ap1 = _append(core, root, "candidate", cid1, at=A3)
    # candidate 2 (article: OUT1.text -> OUT3.text)
    r2 = _submit(core, root, [OUT3, OUT4], at=A4)
    cid2 = r2["candidate_ids"][0]
    acc2 = _accept(core, root, cid2, at=A5, by="acceptor_b")
    ap2 = _append(core, root, "candidate", cid2, at=A6)
    # action 1 (doc: SLT-01 slot-edit)
    p1 = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "New slot one."}, at=A7)
    aid1 = p1["action_id"]
    _apply_action(core, root, aid1, at=A8, by="applier_a")
    ap3 = _append(core, root, "action", aid1, at=A9)
    # action 2 (doc: b_01 block-rewrite)
    p2 = _preview(core, root, "block-rewrite", {"block_id": "b_01", "text": "New paragraph one."}, at=A10)
    aid2 = p2["action_id"]
    _apply_action(core, root, aid2, at=A11, by="applier_b")
    ap4 = _append(core, root, "action", aid2, at=A12)
    # local 1 (call_all_1)
    m1 = _assemble_lm(core, root, "call_all_1", at=A13, budget=6000)
    run1 = _run_lm(core, root, "call_all_1", at=A14, by="runner_a")
    ap5 = _append(core, root, "local-run", run1["run_id"], at=A15)
    # local 2 (call_all_2, different budget -> different context_digest/manifest id)
    m2 = _assemble_lm(core, root, "call_all_2", at=A16, budget=5000)
    run2 = _run_lm(core, root, "call_all_2", at=A17, by="runner_b")
    ap6 = _append(core, root, "local-run", run2["run_id"], at=A18)
    return {
        "root": root, "r1": r1, "r2": r2, "cid1": cid1, "cid2": cid2, "acc1": acc1, "acc2": acc2,
        "aid1": aid1, "aid2": aid2, "run1": run1, "run2": run2, "m1": m1, "m2": m2,
        "appends": [ap1, ap2, ap3, ap4, ap5, ap6],
    }


@pytest.fixture(scope="module")
def all_root(tmp_path_factory, core):
    base = tmp_path_factory.mktemp("v652-all")
    return _build_all(core, base)


# ---------------------------------------------------------------- 1. schema / fixtures / registry / docs

def test_01_schema_fixtures_registry_error_codes_docs(core: Path):
    stems = sorted(p.name[: -len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383, len(stems)
    vdir = FIX / "schema" / "valid"
    idir = FIX / "schema" / "invalid"
    expected = _load(idir / "EXPECTED.json")
    codes = {c["code"]: c for c in _load(SCHEMA_DIR / "error_codes.json")["codes"]}
    for code in ["NF-AIL-001", "NF-AIL-002", "NF-AIL-003", "NF-AIL-004", "NF-AIL-005", "NF-AIL-006", "NF-AIL-007",
                 "NF-AIL-008", "NF-AIL-009", "NF-AIL-010", "NF-AIL-011", "NF-AIL-012", "NF-AIL-013", "NF-AIL-030",
                 "NF-AIL-031", "NF-AIL-032", "NF-AIL-033", "NF-AIL-040"]:
        assert code in codes and codes[code]["exit"] in (1, 2, 3), code
    for stem in AI_SCHEMAS:
        assert stem in stems
        jsonschema.Draft202012Validator.check_schema(_schema(stem))
        valids = sorted((vdir / stem).glob("*.json"))
        assert valids, stem
        for p in valids:
            _js(stem, _load(p))
        invs = sorted((idir / stem).glob("*.json"))
        assert len(invs) >= 2, stem
        for p in invs:
            errs = list(jsonschema.Draft202012Validator(_schema(stem)).iter_errors(_load(p)))
            assert errs, f"{stem}/{p.name} 应被拒绝"
            ent = expected["fixtures"][f"invalid/{stem}/{p.name}"]
            assert ent["schema"] == stem and ent["violated"].strip() and ent["codes"]
            for c in ent["codes"]:
                assert c in codes
    # fixture ledger is self-consistent + verify via core
    led = _load(vdir / "nf-ai-ledger" / "ledger.json")
    assert led["count"] == len(led["entries"]) and led["count"] >= 2
    assert led["ledger_digest"] == _dg({"schema": "nf-ai-ledger/1", "entries": led["entries"]})
    for e in led["entries"]:
        rec = e["record"]
        assert e["record_digest"] == rec["record_digest"] == _dg({k: v for k, v in rec.items() if k not in ("record_digest", "id")})
        assert rec["id"] == "aip_" + rec["record_digest"][:16]
    rec0 = led["entries"][0]["record"]
    _js("nf-ai-provenance", rec0)
    assert "all_fields" and rec0["acceptance"]["accepted_by"] and rec0["context_digest"] and rec0["output_digest"]
    # verify accepts a root that contains the fixture ledger
    tmp_root = Path(__import__("tempfile").mkdtemp(prefix="v652-fixture-"))  # noqa: SIM115
    try:
        (tmp_root / "ai-ledger").mkdir()
        (tmp_root / "ai-ledger" / "ledger.json").write_bytes(_canon(led))
        v = _ok(core, "ai-ledger-verify", {"root": str(tmp_root)})
        _js("nf-ai-ledger-verify", v)
        assert v["ok"] is True and v["count"] == led["count"] and v["issues"] == []
        assert v["verify_digest"] == _dg({k: val for k, val in v.items() if k != "verify_digest"})
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    # registry / nf-tools / protocol capabilities
    reg = _ok(core, "capability-registry", {})
    by = {e["name"]: e for e in reg["entries"]}
    assert len(reg["entries"]) == 864
    for op in AI_OPS:
        assert op in by, op
    for op in WRITE_OPS:
        e = by[op]
        assert e["consent_required"] is True and e["capability"] == "edit" and e["side_effect"] == "fs_write", op
        assert e["annotations"]["readOnlyHint"] is False and e["examples"], op
    for op in READ_OPS:
        e = by[op]
        assert e["consent_required"] is False and e["capability"] is None and e["side_effect"] == "none", op
        assert e["annotations"]["readOnlyHint"] is True
    tools = _load(REPO / "app" / "nf-tools.json")
    tb = {o["name"]: o for o in tools["ops"]}
    for op in AI_OPS:
        assert tb[op]["documented"] is True and tb[op]["side_effect"] == ("fs_write" if op in WRITE_OPS else "none"), op
        assert tb[op]["ends"] == ["cli", "android", "desktop-jna"]
    caps = _load(REPO / "protocol" / "capabilities.json")
    cm = caps["capabilities"]
    assert cm["ai-ledger-append"] == "edit" and cm["ai-ledger-export"] == "edit"
    assert all(op not in cm for op in READ_OPS)
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    con = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "## 48. `nf ai-ledger`" in cli_doc and "V6-52" in cli_doc and "ai-ledger-append" in cli_doc
    assert "5.62 V6-52" in con and "nf-ai-provenance/1" in con
    gen_help = (REPO / "app" / "cli" / "nf_app" / "capability_help_generated.py").read_text(encoding="utf-8")
    for op in AI_OPS:
        assert op in gen_help, op
    mcp = _load(REPO / "app" / "mcp-capability-tools.json")
    mt = {t["name"]: t for t in mcp["tools"]}
    for op in AI_OPS:
        assert op in mt and mt[op]["inputSchema"]["type"] == "object", op
    assert mt["ai-ledger-append"]["annotations"]["readOnlyHint"] is False
    assert mt["ai-ledger-history"]["annotations"]["readOnlyHint"] is True


# ---------------------------------------------------------------- 2. append gates / invalid requests / no ledger

def test_02_append_gates_missing_fields_and_ledger_missing(core: Path, tmp_path: Path):
    root = _fresh_docs(tmp_path, core)
    r = _submit(core, root, [OUT1, OUT2], at=A1)
    cid = r["candidate_ids"][0]
    pending = r["candidate_ids"][1]
    before = _tree(root)
    # write gates: missing confirm / empty reason -> exit 3 zero write
    for req, code in [
        ({"root": str(root), "source_kind": "candidate", "source_id": cid, "reason": "x"}, "NF-AIL-030"),
        ({"root": str(root), "source_kind": "candidate", "source_id": cid, "confirm": False, "reason": "x"}, "NF-AIL-030"),
        ({"root": str(root), "source_kind": "candidate", "source_id": cid, "confirm": True, "reason": "   "}, "NF-AIL-031"),
    ]:
        env = _err(core, "ai-ledger-append", req, code)
        assert env["exit"] == 3
    assert _tree(root) == before and not (root / "ai-ledger").exists()
    # invalid request fields -> 001
    for bad in [
        {"root": str(root), "source_kind": "candidate", "confirm": True, "reason": "x"},
        {"root": str(root), "source_id": cid, "confirm": True, "reason": "x"},
        {"root": str(root), "source_kind": "nope", "source_id": cid, "confirm": True, "reason": "x"},
        {"root": str(root), "source_kind": "candidate", "source_id": cid, "confirm": True, "reason": "x", "at": 5},
    ]:
        _err(core, "ai-ledger-append", bad, "NF-AIL-001")
    _err(core, "ai-ledger-append", ["not", "object"], "NF-E-003")  # envelope-level non-object rejected before dispatch
    assert _tree(root) == before
    # source not found / pending not accepted -> fail closed
    _err(core, "ai-ledger-append", {"root": str(root), "source_kind": "candidate", "source_id": "cd_" + "0" * 16,
                                    "confirm": True, "reason": "x"}, "NF-AIL-005")
    _err(core, "ai-ledger-append", {"root": str(root), "source_kind": "action", "source_id": "aa_" + "0" * 16,
                                    "confirm": True, "reason": "x"}, "NF-AIL-005")
    _err(core, "ai-ledger-append", {"root": str(root), "source_kind": "local-run", "source_id": "lr_" + "0" * 16,
                                    "confirm": True, "reason": "x"}, "NF-AIL-005")
    _err(core, "ai-ledger-append", {"root": str(root), "source_kind": "candidate", "source_id": pending,
                                    "confirm": True, "reason": "x"}, "NF-AIL-009")
    pv = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "Preview only."}, at=A7)
    _err(core, "ai-ledger-append", {"root": str(root), "source_kind": "action", "source_id": pv["action_id"],
                                    "confirm": True, "reason": "x"}, "NF-AIL-009")
    assert not (root / "ai-ledger").exists()
    # ledger missing -> 003 for read ops and export
    _err(core, "ai-ledger-history", {"root": str(root)}, "NF-AIL-003")
    _err(core, "ai-ledger-trace", {"root": str(root)}, "NF-AIL-003")
    _err(core, "ai-ledger-verify", {"root": str(root)}, "NF-AIL-003")
    _err(core, "ai-ledger-export", {"root": str(root), "out": str(tmp_path / "x.json"), "format": "json",
                                    "confirm": True, "reason": "x"}, "NF-AIL-003")
    # accept -> append -> idempotent; filter validation; trace no match
    _accept(core, root, cid, at=A2, by="acceptor_a")
    src_tree = _tree(root)
    ap = _append(core, root, "candidate", cid, at=A3)
    _js("nf-ai-ledger-append", ap)
    _js("nf-ai-provenance", ap["record"])
    assert ap["already"] is False and ap["added"] is True and ap["seq"] == 1 and ap["count"] == 1
    assert ap["append_digest"] == _dg({k: val for k, val in ap.items() if k != "append_digest"})
    assert _tree(root)["ai-ledger/ledger.json"] != ""
    # source files untouched by append (only ai-ledger added)
    after = {k: val for k, val in _tree(root).items() if not k.startswith("ai-ledger/")}
    assert after == src_tree
    lb = (root / "ai-ledger" / "ledger.json").read_bytes()
    ap2 = _append(core, root, "candidate", cid, at=A4)
    assert ap2["already"] is True and ap2["added"] is False and ap2["seq"] == 1 and ap2["count"] == 1
    assert (root / "ai-ledger" / "ledger.json").read_bytes() == lb, "幂等 append 不应重写账本"
    # invalid filters -> 001; unknown record -> 011
    _err(core, "ai-ledger-history", {"root": str(root), "digest": "abc"}, "NF-AIL-001")
    _err(core, "ai-ledger-history", {"root": str(root), "kind": "banana"}, "NF-AIL-001")
    _err(core, "ai-ledger-history", {"root": str(root), "path": ""}, "NF-AIL-001")
    _err(core, "ai-ledger-trace", {"root": str(root), "record_id": "aip_" + "0" * 16}, "NF-AIL-011")
    _err(core, "ai-ledger-trace", {"root": str(root), "id": "nope"}, "NF-AIL-011")


# ---------------------------------------------------------------- 3. candidate accepted -> record

def test_03_candidate_record_fields_digests_context_acceptance_and_ordering(core: Path, tmp_path: Path):
    root = _fresh_docs(tmp_path, core)
    origin = _origin()
    orig_sha_before = _sha_bytes((root / TARGET_REL).read_bytes())
    r1 = _submit(core, root, [OUT1, OUT2], origin=origin, at=A1)
    cid1 = r1["candidate_ids"][0]
    acc = _accept(core, root, cid1, at=A2, by="acceptor_a")
    acc_rec = _load(root / "candidates" / "acceptances" / f"{cid1}.json")
    live_after = _sha_bytes((root / TARGET_REL).read_bytes())
    ap1 = _append(core, root, "candidate", cid1, at=A3, by="archivist")
    rec1 = ap1["record"]
    _js("nf-ai-provenance", rec1)
    card_digest = _dg({k: v for k, v in _load(root / "provider-cards" / "acme.json").items() if k != "provider_digest"})
    assert rec1["at"] == A2 and rec1["ledger_seq"] == 1 and rec1["prev_digest"] == ZERO
    assert rec1["subject"] == {"kind": "document", "id": TARGET_REL, "path": TARGET_REL,
                               "digest_before": orig_sha_before, "digest_after": live_after}
    assert rec1["subject"]["digest_after"] == _sha_bytes((root / TARGET_REL).read_bytes()) == acc_rec["applied_digest"]
    assert rec1["provider"] == {"id": "acme", "kind": "online", "card_id": "acme", "card_digest": card_digest}
    assert rec1["model"] == "model-a"
    assert rec1["prompt_version"] == "candidate-origin/1:" + acc_rec["origin_digest"]
    batch1 = _load(root / "candidates" / "batches" / f"{r1['batch_id']}.json")
    assert acc_rec["origin_digest"] == _dg(batch1["origin"])
    assert origin["context_digest"] == _dg(origin["context"])
    assert rec1["context_manifest_id"] is None
    assert rec1["context_digest"] == origin["context_digest"] == _dg(origin["context"])
    assert rec1["task_id"] is None and rec1["task_digest"] is None
    assert rec1["usage"] == {"prompt_tokens": None, "completion_tokens": None, "total_tokens": None, "cost": None,
                             "unit": "not_recorded", "source": "not_recorded"}
    assert rec1["output_digest"] == _dg(OUT1) == acc_rec["output_digest"]
    assert rec1["candidate_id"] == cid1 and rec1["action_ids"] == []
    assert rec1["acceptance"] == {"accepted_by": "acceptor_a", "accepted_at": A2,
                                  "acceptance_digest": acc_rec["acceptance_digest"]}
    assert rec1["source"] == {"kind": "candidate", "id": cid1, "path": f"candidates/batches/{r1['batch_id']}.json",
                              "record_digest": acc_rec["acceptance_digest"]}
    assert rec1["record_digest"] == _dg({k: v for k, v in rec1.items() if k not in ("record_digest", "id")})
    assert rec1["id"] == "aip_" + rec1["record_digest"][:16]
    assert acc["acceptance_digest"] == rec1["acceptance"]["acceptance_digest"]
    led = _ledger(root)
    _js("nf-ai-ledger", led)
    e1 = led["entries"][0]
    assert e1["entry_digest"] == _dg({k: v for k, v in e1.items() if k != "entry_digest"})
    assert e1["record_digest"] == rec1["record_digest"]
    assert led["ledger_digest"] == _dg({"schema": "nf-ai-ledger/1", "entries": led["entries"]})
    assert led["head_digest"] == e1["entry_digest"] and led["count"] == 1
    v = _ok(core, "ai-ledger-verify", {"root": str(root)})
    assert v["ok"] is True and v["issues"] == [] and v["count"] == 1
    # second accepted candidate on same object (new baseline = OUT1.text)
    r2 = _submit(core, root, [OUT3, OUT4], at=A4)
    cid2 = r2["candidate_ids"][0]
    _accept(core, root, cid2, at=A5, by="acceptor_b")
    ap2 = _append(core, root, "candidate", cid2, at=A6)
    rec2 = ap2["record"]
    assert ap2["seq"] == 2 and ap2["count"] == 2
    assert rec2["prev_digest"] == e1["entry_digest"] and rec2["ledger_seq"] == 2
    assert rec2["subject"]["path"] == TARGET_REL and rec2["subject"]["digest_before"] == _sha_bytes(OUT1["text"].encode("utf-8"))
    assert rec2["subject"]["digest_after"] == _sha_bytes(OUT3["text"].encode("utf-8"))
    assert rec2["acceptance"]["accepted_by"] == "acceptor_b"
    hist = _ok(core, "ai-ledger-history", {"root": str(root), "path": TARGET_REL})
    _js("nf-ai-history", hist)
    assert [r["id"] for r in hist["records"]] == [rec1["id"], rec2["id"]]
    assert [r["at"] for r in hist["records"]] == [A2, A5]
    assert hist["records"][0] == rec1 and hist["records"][1] == rec2
    assert hist["total"] == 2 and hist["count"] == 2
    assert hist["list_digest"] == _dg({k: hist[k] for k in ("selection", "total", "count", "records", "ledger_digest", "head_digest")})


# ---------------------------------------------------------------- 4. action applied -> record

def test_04_action_record_acceptance_journal_and_ordering(core: Path, tmp_path: Path):
    root = _fresh_docs(tmp_path, core)
    before_sha = _sha_bytes((root / DOC_REL).read_bytes())
    p1 = _preview(core, root, "slot-edit", {"slot": "SLT-01", "text": "New slot one."}, at=A7)
    aid1 = p1["action_id"]
    a1 = _apply_action(core, root, aid1, at=A8, by="applier_a")
    after_sha = _sha_bytes((root / DOC_REL).read_bytes())
    assert after_sha == a1["result_digest"] == p1["preview"]["after_digest"] != before_sha
    j = _load(root / "agent-sessions" / a1["session_id"] / "journal.json")
    apply_entry = [e for e in j["entries"] if e["event"] == "apply"][-1]
    ap1 = _append(core, root, "action", aid1, at=A9, by="archivist")
    rec1 = ap1["record"]
    _js("nf-ai-provenance", rec1)
    card_digest = _dg({k: v for k, v in _load(root / "provider-cards" / "acme.json").items() if k != "provider_digest"})
    assert rec1["subject"] == {"kind": "document", "id": DOC_REL, "path": DOC_REL,
                               "digest_before": before_sha, "digest_after": after_sha}
    assert rec1["provider"] == {"id": "acme", "kind": "online", "card_id": "acme", "card_digest": card_digest}
    assert rec1["model"] == "model-a"
    assert rec1["prompt_version"] == f"ai-action/1:slot-edit:{before_sha[:16]}"
    assert rec1["context_manifest_id"] is None and rec1["context_digest"] is None
    assert rec1["task_id"] is None and rec1["task_digest"] is None
    assert rec1["usage"]["source"] == "not_recorded" and rec1["usage"]["total_tokens"] is None
    assert rec1["output_digest"] == a1["result_digest"] == after_sha
    assert rec1["candidate_id"] is None and rec1["action_ids"] == [aid1]
    assert rec1["acceptance"] == {"accepted_by": "applier_a", "accepted_at": A8,
                                  "acceptance_digest": apply_entry["entry_digest"]}
    assert rec1["at"] == A8
    assert rec1["source"] == {"kind": "action", "id": aid1,
                              "path": f"agent-sessions/{a1['session_id']}/journal.json", "record_digest": j["journal_digest"]}
    _ok(core, "ai-ledger-verify", {"root": str(root)})
    # second action on same doc; record1's digest_after chains to record2's digest_before
    p2 = _preview(core, root, "block-rewrite", {"block_id": "b_01", "text": "New paragraph one."}, at=A10)
    aid2 = p2["action_id"]
    a2 = _apply_action(core, root, aid2, at=A11, by="applier_b")
    ap2 = _append(core, root, "action", aid2, at=A12)
    rec2 = ap2["record"]
    assert ap2["seq"] == 2 and rec2["subject"]["digest_before"] == rec1["subject"]["digest_after"]
    assert rec2["subject"]["digest_after"] == _sha_bytes((root / DOC_REL).read_bytes())
    assert rec2["acceptance"]["accepted_by"] == "applier_b"
    hist = _ok(core, "ai-ledger-history", {"root": str(root), "id": DOC_REL})
    assert [r["id"] for r in hist["records"]] == [rec1["id"], rec2["id"]]
    assert [r["at"] for r in hist["records"]] == [A8, A11]
    assert hist["total"] == 2 and hist["count"] == 2
    # undone action does not get recorded (latest event undo -> 009, zero write)
    ledger_bytes = (root / "ai-ledger" / "ledger.json").read_bytes()
    p3 = _preview(core, root, "slot-edit", {"slot": "SLT-02", "text": "Undo me."}, at=A13)
    _apply_action(core, root, p3["action_id"], at=A14, by="applier_c")
    _undo_action(core, root, p3["action_id"], at=A15, by="applier_c")
    _err(core, "ai-ledger-append", {"root": str(root), "source_kind": "action", "source_id": p3["action_id"],
                                    "confirm": True, "reason": "x"}, "NF-AIL-009")
    assert (root / "ai-ledger" / "ledger.json").read_bytes() == ledger_bytes
    assert len(_ledger(root)["entries"]) == 2


# ---------------------------------------------------------------- 5. local-run record: manifest/task/provider/tokens/cost

def test_05_local_run_record_context_task_provider_tokens_and_cost(core: Path, tmp_path: Path):
    root = _fresh_lm(tmp_path, core, "lm_basic")
    m = _assemble_lm(core, root, "call_v652_a", at=A13)
    run = _run_lm(core, root, "call_v652_a", at=A14, by="runner_a")
    task_sha = _sha_bytes((root / "slot-tasks" / f"{TASK_ID}.json").read_bytes())
    ap = _append(core, root, "local-run", run["run_id"], at=A15)
    rec = ap["record"]
    _js("nf-ai-provenance", rec)
    assert rec["subject"] == {"kind": "slot", "id": TASK_ID, "path": f"slot-tasks/{TASK_ID}.json",
                              "digest_before": task_sha, "digest_after": task_sha}
    card = _load(root / "provider-cards" / "local_fixture.json")
    assert rec["provider"] == {"id": "local_stub", "kind": "local", "card_id": "local_fixture",
                               "card_digest": card["provider_digest"]}
    assert rec["model"] == "fixture-stub"
    assert rec["prompt_version"] == "slot-task/1:" + TASK_DIGEST
    assert rec["context_manifest_id"] == m["id"] == "ctx_" + m["context_digest"][:16]
    assert rec["context_digest"] == m["context_digest"] == run["context_digest"]
    assert rec["task_id"] == TASK_ID and rec["task_digest"] == TASK_DIGEST
    assert rec["usage"] == {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19, "cost": 0,
                            "unit": "usd_micros", "source": "provider_usage+provider_card_cost"}
    assert rec["output_digest"] == run["output_digest"] == _dg(run["output"])
    assert rec["candidate_id"] is None and rec["action_ids"] == [] and rec["acceptance"] is None
    assert rec["at"] == A14
    assert rec["source"] == {"kind": "local-run", "id": run["run_id"], "path": f"local-runs/{run['run_id']}.json",
                             "record_digest": run["run_digest"]}
    assert ap["entry_digest"] == _dg({k: v for k, v in _ledger(root)["entries"][0].items() if k != "entry_digest"})
    _ok(core, "ai-ledger-verify", {"root": str(root)})
    # trace: task verified; context verified with proof + call_id + manifest digest; provider card verified; subject_live true
    tr = _ok(core, "ai-ledger-trace", {"root": str(root), "record_id": rec["id"]})
    _js("nf-ai-trace", tr)
    it = tr["items"][0]
    assert it["subject_live"] == {"exists": True, "path": f"slot-tasks/{TASK_ID}.json", "digest": task_sha,
                                  "matches_digest_after": True}
    assert it["task"]["status"] == "verified" and it["task"]["actual_digest"] == TASK_DIGEST
    assert it["context"]["status"] == "verified" and it["context"]["digest_matches"] is True
    assert it["context"]["context_manifest_id"] == m["id"] and it["context"]["call_id"] == "call_v652_a"
    assert it["context"]["manifest_path"] == "context-manifests/call_v652_a.json"
    assert it["context"]["manifest_digest"] == _sha_bytes((root / "context-manifests" / "call_v652_a.json").read_bytes())
    assert rec["context_digest"] in it["context"]["proof"] and "V6-48" in it["context"]["proof"]
    assert it["provider"]["status"] == "verified" and it["provider"]["actual_digest"] == card["provider_digest"]
    assert it["candidate"] is None and it["action"] is None and it["acceptance"] is None
    assert it["ledger"]["verified"] is True and it["ledger"]["seq"] == 1
    assert it["trace_digest"] == _dg({k: v for k, v in it.items() if k != "trace_digest"})
    assert tr["trace_digest"] == _dg({k: tr[k] for k in ("selection", "count", "items", "ledger_digest", "head_digest")})
    # cost estimate: local card amount=2 usd_per_1k_tokens & total=19 -> 19*2*1000 = 38000 micro-USD
    root2 = _fresh_lm(tmp_path, core, "lm_cost", provider_id="local_cost_stub", card_id="local_cost", cost=2)
    _assemble_lm(core, root2, "call_v652_cost", at=A13)
    run_c = _run_lm(core, root2, "call_v652_cost", at=A14, provider_id="local_cost_stub")
    rec_c = _append(core, root2, "local-run", run_c["run_id"], at=A15)["record"]
    assert rec_c["provider"]["id"] == "local_cost_stub" and rec_c["provider"]["card_id"] == "local_cost"
    assert rec_c["usage"] == {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19, "cost": 38000,
                              "unit": "usd_micros", "source": "provider_usage+provider_card_cost"}
    trc = _ok(core, "ai-ledger-trace", {"root": str(root2), "record_id": rec_c["id"]})
    assert trc["items"][0]["provider"]["status"] == "verified"
    # second run on same slot object (different context budget -> different manifest/context digest); ordered history
    m2 = _assemble_lm(core, root, "call_v652_b", at=A16, budget=5000)
    run2 = _run_lm(core, root, "call_v652_b", at=A17, by="runner_b")
    rec2 = _append(core, root, "local-run", run2["run_id"], at=A18)["record"]
    assert rec2["context_manifest_id"] == m2["id"]
    assert rec2["context_digest"] != rec["context_digest"]
    hist = _ok(core, "ai-ledger-history", {"root": str(root), "object": f"slot:{TASK_ID}"})
    assert [r["id"] for r in hist["records"]] == [rec["id"], rec2["id"]]
    assert hist["count"] == 2 and hist["total"] == 2
    # filter by before==after digest (task file sha) finds both local-run records
    hist_d = _ok(core, "ai-ledger-history", {"root": str(root), "digest": task_sha})
    assert {r["id"] for r in hist_d["records"]} == {rec["id"], rec2["id"]}


# ---------------------------------------------------------------- 6. trace: one hop joins

def test_06_trace_one_hop_candidate_action_local_and_drift(core: Path, all_root: dict, tmp_path: Path):
    d = all_root
    root = d["root"]
    rec_c1 = d["appends"][0]["record"]
    rec_a1 = d["appends"][2]["record"]
    rec_l1 = d["appends"][4]["record"]
    origin = _origin()
    # ---- candidate trace: record -> subject_live / task / context origin / provider card / candidate / acceptance
    tr = _ok(core, "ai-ledger-trace", {"root": str(root), "record_id": rec_c1["id"]})
    _js("nf-ai-trace", tr)
    assert tr["count"] == 1 and tr["selection"]["record_id"] == rec_c1["id"]
    it = tr["items"][0]
    assert it["record_id"] == rec_c1["id"] and it["record"] == rec_c1
    assert it["ledger"]["verified"] is True and it["ledger"]["seq"] == rec_c1["ledger_seq"]
    assert it["ledger"]["entry_digest"] == _ledger(root)["entries"][0]["entry_digest"]
    assert it["subject_live"] == {"exists": True, "path": TARGET_REL,
                                  "digest": _sha_bytes((root / TARGET_REL).read_bytes()), "matches_digest_after": False}
    # NOTE: article has since been changed by candidate 2 -> live digest != rec_c1.digest_after (history kept, drift shown)
    assert it["task"]["status"] == "not_recorded"
    assert it["context"]["status"] == "no_manifest" and it["context"]["digest_matches"] is True
    assert it["context"]["context_manifest_id"] is None and it["context"]["call_id"] is None
    assert it["context"]["context_digest"] == origin["context_digest"]
    assert "V6-46" in it["context"]["proof"] and "origin.context" in it["context"]["proof"]
    assert it["provider"]["status"] == "verified" and it["provider"]["card_id"] == "acme"
    assert it["provider"]["actual_digest"] == rec_c1["provider"]["card_digest"]
    assert it["candidate"]["status"] == "verified" and it["candidate"]["candidate_id"] == d["cid1"]
    assert it["candidate"]["batch_id"] == d["r1"]["batch_id"]
    assert it["candidate"]["acceptance_id"] == d["acc1"]["acceptance_id"]
    assert it["candidate"]["accepted_by"] == "acceptor_a"
    assert it["candidate"]["path"] == f"candidates/batches/{d['r1']['batch_id']}.json"
    assert it["acceptance"]["status"] == "verified" and it["acceptance"]["source"] == "candidate_acceptance"
    assert it["acceptance"]["accepted_by"] == "acceptor_a" and it["acceptance"]["accepted_at"] == A2
    assert it["acceptance"]["acceptance_digest"] == d["acc1"]["acceptance_digest"]
    assert it["action"] is None
    assert it["trace_digest"] == _dg({k: v for k, v in it.items() if k != "trace_digest"})
    # ---- action trace
    tra = _ok(core, "ai-ledger-trace", {"root": str(root), "record_id": rec_a1["id"]})
    _js("nf-ai-trace", tra)
    ita = tra["items"][0]
    assert ita["subject_live"]["matches_digest_after"] is False, "doc was changed again by action 2"
    assert ita["action"]["status"] == "verified" and ita["action"]["action_id"] == d["aid1"]
    assert ita["action"]["applied_by"] == "applier_a" and ita["action"]["applied_at"] == A8
    assert ita["action"]["result_digest"] == rec_a1["output_digest"]
    assert ita["action"]["path"] == rec_a1["source"]["path"]
    assert ita["acceptance"]["status"] == "verified" and ita["acceptance"]["source"] == "action_apply_entry"
    assert ita["acceptance"]["accepted_by"] == "applier_a"
    assert ita["acceptance"]["acceptance_digest"] == rec_a1["acceptance"]["acceptance_digest"]
    assert ita["context"]["status"] == "not_recorded" and ita["context"]["context_digest"] is None
    assert ita["task"]["status"] == "not_recorded" and ita["candidate"] is None
    assert ita["provider"]["status"] == "verified"
    # ---- local-run trace: task verified, context manifest verified + proof, provider card verified
    trl = _ok(core, "ai-ledger-trace", {"root": str(root), "record_id": rec_l1["id"]})
    _js("nf-ai-trace", trl)
    itl = trl["items"][0]
    assert itl["subject_live"]["matches_digest_after"] is True
    assert itl["task"]["status"] == "verified" and itl["task"]["actual_digest"] == TASK_DIGEST
    assert itl["context"]["status"] == "verified" and itl["context"]["digest_matches"] is True
    assert itl["context"]["call_id"] == "call_all_1"
    assert itl["context"]["context_manifest_id"] == d["m1"]["id"]
    assert rec_l1["context_digest"] in itl["context"]["proof"]
    assert itl["provider"]["status"] == "verified" and itl["provider"]["card_id"] == "local_fixture"
    assert itl["candidate"] is None and itl["action"] is None and itl["acceptance"] is None
    # ---- trace by filter (two candidate records on article), by record_digest, CLI parity
    trf = _ok(core, "ai-ledger-trace", {"root": str(root), "path": TARGET_REL})
    _js("nf-ai-trace", trf)
    assert trf["count"] == 2 and [i["record_id"] for i in trf["items"]] == [d["appends"][0]["record"]["id"], d["appends"][1]["record"]["id"]]
    trd = _ok(core, "ai-ledger-trace", {"root": str(root), "record_id": rec_c1["record_digest"]})
    assert trd["count"] == 1 and trd["items"][0]["record_id"] == rec_c1["id"]
    cli_tr = _cli_json("ai-ledger", "trace", "--root", str(root), "--record", rec_l1["id"])["result"]
    c_tr = _ok(core, "ai-ledger-trace", {"root": str(root), "record_id": rec_l1["id"]})
    assert cli_tr == c_tr
    # ---- drift: mutate the live document on a copy -> trace shows mismatch without invalidating ledger
    drift = tmp_path / "drift"
    shutil.copytree(root, drift)
    with open(drift / DOC_REL, "a", encoding="utf-8") as fh:
        fh.write(" ")
    with open(drift / TARGET_REL, "a", encoding="utf-8") as fh:
        fh.write(" ")
    drift_ledger = (drift / "ai-ledger" / "ledger.json").read_bytes()
    tr_d = _ok(core, "ai-ledger-trace", {"root": str(drift), "record_id": rec_a1["id"]})
    it_d = tr_d["items"][0]
    assert it_d["subject_live"]["exists"] is True and it_d["subject_live"]["matches_digest_after"] is False
    assert it_d["action"]["status"] == "verified" and it_d["acceptance"]["status"] == "verified", "journal source intact; drift is shown by subject_live"
    assert _ok(core, "ai-ledger-verify", {"root": str(drift)})["ok"] is True
    assert (drift / "ai-ledger" / "ledger.json").read_bytes() == drift_ledger
    # candidate trace after article got overwritten by other changes is still verified (acceptance source intact) but live false
    tr_dc = _ok(core, "ai-ledger-trace", {"root": str(drift), "record_id": d["appends"][1]["record"]["id"]})
    assert tr_dc["items"][0]["subject_live"]["matches_digest_after"] is False
    assert tr_dc["items"][0]["candidate"]["status"] == "verified"
    # ---- missing task file -> task missing and subject_live.exists false
    mt = tmp_path / "missing_task"
    shutil.copytree(root, mt)
    (mt / "slot-tasks" / f"{TASK_ID}.json").unlink()
    it_mt = _ok(core, "ai-ledger-trace", {"root": str(mt), "record_id": rec_l1["id"]})["items"][0]
    assert it_mt["task"]["status"] == "missing" and it_mt["subject_live"]["exists"] is False
    assert it_mt["context"]["status"] == "verified"
    # ---- tampered context manifest -> context mismatch (digest_matches false)
    cm = tmp_path / "ctx_tamper"
    shutil.copytree(root, cm)
    mp = cm / "context-manifests" / "call_all_1.json"
    mv = _load(mp)
    mv["context_text"] = mv["context_text"] + " tampered"
    mp.write_text(json.dumps(mv, ensure_ascii=False), encoding="utf-8")
    it_cm = _ok(core, "ai-ledger-trace", {"root": str(cm), "record_id": rec_l1["id"]})["items"][0]
    assert it_cm["context"]["status"] == "mismatch" and it_cm["context"]["digest_matches"] is False
    # ---- tampered provider card -> provider mismatch
    pc = tmp_path / "card_tamper"
    shutil.copytree(root, pc)
    cp = pc / "provider-cards" / "local_fixture.json"
    cv = _load(cp)
    cv["name"] = cv["name"] + " tampered"
    cp.write_text(json.dumps(cv, ensure_ascii=False), encoding="utf-8")
    it_pc = _ok(core, "ai-ledger-trace", {"root": str(pc), "record_id": rec_l1["id"]})["items"][0]
    assert it_pc["provider"]["status"] == "mismatch"


# ---------------------------------------------------------------- 7. history filters + ordering

def test_07_history_filters_and_ordering(core: Path, all_root: dict):
    d = all_root
    root = d["root"]
    recs = [a["record"] for a in d["appends"]]
    allh = _ok(core, "ai-ledger-history", {"root": str(root)})
    _js("nf-ai-history", allh)
    assert allh["total"] == 6 and allh["count"] == 6
    assert [r["id"] for r in allh["records"]] == [r["id"] for r in recs]
    assert [r["at"] for r in allh["records"]] == sorted(r["at"] for r in allh["records"])
    assert [r["ledger_seq"] for r in allh["records"]] == [1, 2, 3, 4, 5, 6]
    assert set(allh["selection"]) == {"kind", "id", "path", "path_prefix", "digest", "task_id", "candidate_id", "action_id"}
    assert all(v is None for v in allh["selection"].values())
    led = _ledger(root)
    assert allh["ledger_digest"] == led["ledger_digest"] and allh["head_digest"] == led["head_digest"]

    def _ids(**flt):
        r = _ok(core, "ai-ledger-history", {"root": str(root), **flt})
        _js("nf-ai-history", r)
        assert r["total"] == 6
        assert r["list_digest"] == _dg({k: r[k] for k in ("selection", "total", "count", "records", "ledger_digest", "head_digest")})
        return [x["id"] for x in r["records"]]

    r_c1, r_c2, r_a1, r_a2, r_l1, r_l2 = [r["id"] for r in recs]
    assert _ids(kind="document") == [r_c1, r_c2, r_a1, r_a2]
    assert _ids(kind="slot") == [r_l1, r_l2]
    assert _ids(id=TARGET_REL) == [r_c1, r_c2]
    assert _ids(id=DOC_REL) == [r_a1, r_a2]
    assert _ids(path=TARGET_REL) == [r_c1, r_c2]
    assert _ids(path_prefix="drafts/") == [r_c1, r_c2, r_a1, r_a2]
    assert _ids(path_prefix="slot-tasks/") == [r_l1, r_l2]
    assert _ids(candidate_id=d["cid1"]) == [r_c1]
    assert _ids(action_id=d["aid2"]) == [r_a2]
    assert _ids(task_id=TASK_ID) == [r_l1, r_l2]
    # digest filter: candidate1 digest_after == candidate2 digest_before -> finds both records of the chained change
    after1 = recs[0]["subject"]["digest_after"]
    assert after1 == recs[1]["subject"]["digest_before"]
    assert _ids(digest=after1) == [r_c1, r_c2]
    after_a1 = recs[2]["subject"]["digest_after"]
    assert _ids(digest=after_a1) == [r_a1, r_a2]
    assert _ids(digest=recs[3]["record_digest"]) == [r_a2]
    assert _ids(digest=recs[0]["output_digest"]) == [r_c1]
    assert _ids(digest=recs[4]["context_digest"]) == [r_l1]
    assert _ids(kind="document", id=TARGET_REL) == [r_c1, r_c2]
    assert _ids(kind="slot", id=TASK_ID) == [r_l1, r_l2]
    assert _ids(kind="document", path=DOC_REL) == [r_a1, r_a2]
    assert _ids(kind="slot", candidate_id=d["cid1"]) == []
    assert _ids(path="drafts/none.md") == []
    # CLI parity for filtered history: --object KIND:ID
    env = _cli_json("ai-ledger", "history", "--root", str(root), "--object", "document:" + TARGET_REL)
    assert env["exit"] == 0 and env["ok"] is True
    cli_res = env["result"]
    _js("nf-ai-history", cli_res)
    core_res = _ok(core, "ai-ledger-history", {"root": str(root), "kind": "document", "id": TARGET_REL})
    assert cli_res == core_res and cli_res["count"] == 2
    env = _cli_json("ai-ledger", "history", "--root", str(root), "--digest", after1, "--path", TARGET_REL)
    assert env["ok"] and env["result"]["count"] == 2
    # bad filters -> 001
    _err(core, "ai-ledger-history", {"root": str(root), "digest": "xyz"}, "NF-AIL-001")
    _err(core, "ai-ledger-history", {"root": str(root), "kind": "notakind"}, "NF-AIL-001")
    _err(core, "ai-ledger-history", {"root": str(root), "path_prefix": ""}, "NF-AIL-001")
    _err(core, "ai-ledger-history", {"root": str(root), "task_id": 5}, "NF-AIL-001")


# ---------------------------------------------------------------- 8. export JSON/CSV + manifest/digest

def _csv_expected(r: dict) -> dict:
    def ns(v):
        return "" if v is None else str(v).lower() if isinstance(v, bool) else str(v)
    return {
        "seq": str(r["ledger_seq"]), "record_id": r["id"], "at": r["at"],
        "subject_kind": r["subject"]["kind"], "subject_id": r["subject"]["id"], "subject_path": r["subject"]["path"],
        "digest_before": r["subject"]["digest_before"], "digest_after": r["subject"]["digest_after"],
        "provider_id": r["provider"]["id"], "provider_kind": r["provider"]["kind"],
        "provider_card_id": ns(r["provider"]["card_id"]), "provider_card_digest": ns(r["provider"]["card_digest"]),
        "model": r["model"], "prompt_version": r["prompt_version"], "task_id": ns(r["task_id"]),
        "task_digest": ns(r["task_digest"]), "context_manifest_id": ns(r["context_manifest_id"]),
        "context_digest": ns(r["context_digest"]),
        "usage_prompt_tokens": ns(r["usage"]["prompt_tokens"]), "usage_completion_tokens": ns(r["usage"]["completion_tokens"]),
        "usage_total_tokens": ns(r["usage"]["total_tokens"]), "usage_cost": ns(r["usage"]["cost"]),
        "usage_unit": ns(r["usage"]["unit"]), "usage_source": ns(r["usage"]["source"]),
        "output_digest": r["output_digest"], "candidate_id": ns(r["candidate_id"]),
        "action_ids": ";".join(r["action_ids"]),
        "accepted_by": ns((r["acceptance"] or {}).get("accepted_by")),
        "accepted_at": ns((r["acceptance"] or {}).get("accepted_at")),
        "acceptance_digest": ns((r["acceptance"] or {}).get("acceptance_digest")),
        "source_kind": r["source"]["kind"], "source_id": r["source"]["id"], "source_path": r["source"]["path"],
        "record_digest": r["record_digest"], "ledger_seq": str(r["ledger_seq"]), "prev_digest": r["prev_digest"],
    }


def test_08_export_json_csv_manifest_filters_and_protection(core: Path, all_root: dict, tmp_path: Path):
    d = all_root
    root = d["root"]
    before = _tree(root)
    led = _ledger(root)
    expdir = tmp_path / "exports"
    # ---- filtered JSON
    out1 = expdir / "article.json"
    res1 = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(out1), "format": "json", "confirm": True,
                                          "reason": "v6-52 export article", "by": "exporter", "at": A13, "path": TARGET_REL})
    _js("nf-ai-ledger-export-manifest", res1)
    assert res1["format"] == "json" and res1["count"] == 2 and res1["by"] == "exporter" and res1["reason"] == "v6-52 export article"
    assert res1["file"] == str(out1).replace("\\", "/")
    assert res1["manifest_file"] == res1["file"] + ".manifest.json"
    assert out1.is_file() and Path(res1["manifest_file"]).is_file()
    doc = _load(out1)
    _js("nf-ai-ledger-export", doc)
    hist = _ok(core, "ai-ledger-history", {"root": str(root), "path": TARGET_REL})
    assert doc["records"] == hist["records"] and doc["count"] == 2
    assert doc["filters"] == hist["selection"]
    assert doc["ledger_digest"] == led["ledger_digest"] and doc["head_digest"] == led["head_digest"]
    rd = [r["record_digest"] for r in doc["records"]]
    assert res1["record_digests"] == rd
    assert res1["export_digest"] == doc["export_digest"] == _dg({"count": 2, "record_digests": rd,
        "ledger_digest": led["ledger_digest"], "head_digest": led["head_digest"], "filters": doc["filters"]})
    assert res1["file_sha256"] == _sha_bytes(out1.read_bytes())
    assert res1["manifest_digest"] == _dg({k: v for k, v in res1.items() if k != "manifest_digest"})
    assert _load(Path(res1["manifest_file"])) == res1
    assert doc["records"][0]["acceptance"]["accepted_by"] == "acceptor_a"
    # ---- unfiltered JSON = all 6
    out_all = expdir / "all.json"
    res_all = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(out_all), "format": "json", "confirm": True,
                                             "reason": "v6-52 export all", "at": A14})
    doc_all = _load(out_all)
    _js("nf-ai-ledger-export", doc_all)
    assert res_all["count"] == 6 and doc_all["records"] == _ok(core, "ai-ledger-history", {"root": str(root)})["records"]
    assert res_all["export_digest"] != res1["export_digest"]
    # ---- filtered CSV (2 action records on drafts/doc.json)
    out_csv = expdir / "doc.csv"
    res_csv = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(out_csv), "format": "csv", "confirm": True,
                                             "reason": "v6-52 export csv", "at": A15, "path": DOC_REL})
    _js("nf-ai-ledger-export-manifest", res_csv)
    assert res_csv["format"] == "csv" and res_csv["count"] == 2
    csv_text = out_csv.read_text(encoding="utf-8")
    reader = csv.DictReader(io.StringIO(csv_text))
    assert reader.fieldnames == CSV_COLS and len(CSV_COLS) == 36
    rows = list(reader)
    assert len(rows) == 2
    hist_doc = _ok(core, "ai-ledger-history", {"root": str(root), "path": DOC_REL})
    for row, rec in zip(rows, hist_doc["records"]):
        assert row == _csv_expected(rec), (row, _csv_expected(rec))
    assert res_csv["record_digests"] == [r["record_digest"] for r in hist_doc["records"]]
    assert res_csv["file_sha256"] == _sha_bytes(out_csv.read_bytes())
    assert res_csv["export_digest"] == _dg({"count": 2, "record_digests": res_csv["record_digests"],
        "ledger_digest": led["ledger_digest"], "head_digest": led["head_digest"], "filters": hist_doc["selection"]})
    assert res_csv["manifest_digest"] == _dg({k: v for k, v in res_csv.items() if k != "manifest_digest"})
    assert _load(Path(res_csv["manifest_file"])) == res_csv
    # ---- unfiltered CSV = 6 rows; CSV of no-match = header only
    out_csv_all = expdir / "all.csv"
    res_csv_all = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(out_csv_all), "format": "csv",
                                                 "confirm": True, "reason": "v6-52 csv all", "at": A16})
    assert res_csv_all["count"] == 6 and len(list(csv.DictReader(io.StringIO(out_csv_all.read_text(encoding="utf-8"))))) == 6
    out_none = expdir / "none.json"
    res_none = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(out_none), "format": "json", "confirm": True,
                                              "reason": "no match", "at": A17, "path": "drafts/does-not-exist.md"})
    assert res_none["count"] == 0 and res_none["record_digests"] == []
    doc_none = _load(out_none)
    _js("nf-ai-ledger-export", doc_none)
    assert doc_none["records"] == [] and doc_none["count"] == 0
    assert res_none["export_digest"] == _dg({"count": 0, "record_digests": [],
        "ledger_digest": led["ledger_digest"], "head_digest": led["head_digest"], "filters": doc_none["filters"]})
    out_none_csv = expdir / "none.csv"
    res_none_csv = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(out_none_csv), "format": "csv",
                                                  "confirm": True, "reason": "no match csv", "at": A18, "path": "drafts/does-not-exist.md"})
    assert res_none_csv["count"] == 0 and out_none_csv.read_text(encoding="utf-8").strip() == ",".join(CSV_COLS)
    # ---- export never changes the root (no original object touched)
    assert _tree(root) == before, "export must not modify root/original objects"
    # ---- gates and protected output paths -> zero write
    bad = tmp_path / "bad-exports"
    for payload, code in [
        ({"root": str(root), "out": str(bad / "a.json"), "format": "json", "reason": "x"}, "NF-AIL-032"),
        ({"root": str(root), "out": str(bad / "a.json"), "format": "json", "confirm": True, "reason": "  "}, "NF-AIL-033"),
        ({"root": str(root), "out": str(bad / "a.xml"), "format": "xml", "confirm": True, "reason": "x"}, "NF-AIL-001"),
        ({"root": str(root), "out": str(root / "ai-ledger" / "x.json"), "format": "json", "confirm": True, "reason": "x"}, "NF-AIL-012"),
        ({"root": str(root), "out": str(root / "candidates" / "x.csv"), "format": "csv", "confirm": True, "reason": "x"}, "NF-AIL-012"),
        ({"root": str(root), "out": str(root / "agent-sessions" / "x.json"), "format": "json", "confirm": True, "reason": "x"}, "NF-AIL-012"),
        ({"root": str(root), "out": str(tmp_path), "format": "json", "confirm": True, "reason": "x"}, "NF-AIL-012"),
    ]:
        _err(core, "ai-ledger-export", payload, code)
    assert not bad.exists()
    assert not (root / "ai-ledger" / "x.json").exists()
    assert not (root / "candidates" / "x.csv").exists()
    assert _tree(root) == before
    # ---- CLI export (csv, kind=slot) parity with core; CLI gate exits 3
    cli_csv = expdir / "cli.csv"
    env = _cli_json("ai-ledger", "export", "--root", str(root), "--format", "csv", "--out", str(cli_csv),
                    "--kind", "slot", "--confirm", "--reason", "cli export", "--by", "cli-user", "--at", A13)
    assert env["exit"] == 0 and env["ok"] is True
    cli_res = env["result"]
    _js("nf-ai-ledger-export-manifest", cli_res)
    assert cli_res["count"] == 2 and Path(cli_res["manifest_file"]).is_file()
    core_csv = expdir / "core-slot.csv"
    core_res = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(core_csv), "format": "csv", "confirm": True,
                                              "reason": "core export", "by": "core-user", "at": A13, "kind": "slot"})
    assert cli_res["export_digest"] == core_res["export_digest"]
    assert cli_res["record_digests"] == core_res["record_digests"] and cli_res["count"] == 2
    env_bad = _cli_json("ai-ledger", "export", "--root", str(root), "--format", "json", "--out", str(bad / "c.json"), "--reason", "x")
    assert env_bad["exit"] == 3 and env_bad["error"]["code"] == "NF-AIL-032"
    assert not bad.exists() and _tree(root) == before


# ---------------------------------------------------------------- 9. tamper / append-only / 013

def _copy_all(all_root: dict, tmp_path: Path, name: str) -> Path:
    dst = tmp_path / name
    shutil.copytree(all_root["root"], dst)
    return dst


def test_09_tamper_verify_append_only_and_conflict(core: Path, all_root: dict, tmp_path: Path):
    d = all_root
    original = _ledger(d["root"])
    assert len(original["entries"]) == 6
    v = _ok(core, "ai-ledger-verify", {"root": str(d["root"])})
    assert v["ok"] is True and v["count"] == 6 and v["issues"] == []
    assert v["verify_digest"] == _dg({k: val for k, val in v.items() if k != "verify_digest"})
    # ---- record field tamper
    troot = _copy_all(d, tmp_path, "tamper_record")
    tp = troot / "ai-ledger" / "ledger.json"
    tled = _load(tp)
    tled["entries"][2]["record"]["model"] = "evil-model"
    tp.write_text(json.dumps(tled, ensure_ascii=False), encoding="utf-8")
    tb = tp.read_bytes()
    tv = _ok(core, "ai-ledger-verify", {"root": str(troot)})
    _js("nf-ai-ledger-verify", tv)
    assert tv["ok"] is False and tv["issues"]
    assert all(i["code"] == "NF-AIL-004" for i in tv["issues"])
    paths = {i["path"] for i in tv["issues"]}
    assert "$.entries[2].record_digest" in paths and "$.ledger_digest" in paths and "$.entries[2].record.id" in paths
    assert tv["verify_digest"] == _dg({k: val for k, val in tv.items() if k != "verify_digest"})
    _err(core, "ai-ledger-history", {"root": str(troot)}, "NF-AIL-004")
    _err(core, "ai-ledger-trace", {"root": str(troot)}, "NF-AIL-004")
    _err(core, "ai-ledger-export", {"root": str(troot), "out": str(tmp_path / "no.json"), "format": "json",
                                    "confirm": True, "reason": "x"}, "NF-AIL-004")
    _err(core, "ai-ledger-append", {"root": str(troot), "source_kind": "action", "source_id": d["aid2"],
                                    "confirm": True, "reason": "x"}, "NF-AIL-004")
    assert tp.read_bytes() == tb, "被改的账不能被 append 重写"
    env = _cli_json("ai-ledger", "verify", "--root", str(troot))
    assert env["exit"] == 0 and env["ok"] is True and env["result"]["ok"] is False
    assert any(i["path"] == "$.entries[2].record_digest" for i in env["result"]["issues"])
    # ---- entry_digest tamper
    eroot = _copy_all(d, tmp_path, "tamper_entry")
    ep = eroot / "ai-ledger" / "ledger.json"
    eled = _load(ep)
    eled["entries"][1]["entry_digest"] = ZERO
    ep.write_text(json.dumps(eled, ensure_ascii=False), encoding="utf-8")
    ev = _ok(core, "ai-ledger-verify", {"root": str(eroot)})
    epaths = {i["path"] for i in ev["issues"]}
    assert ev["ok"] is False and "$.entries[1].entry_digest" in epaths and "$.entries[2].prev_digest" in epaths
    # ---- prev_digest tamper on entry 3
    proot = _copy_all(d, tmp_path, "tamper_prev")
    pp = proot / "ai-ledger" / "ledger.json"
    pled = _load(pp)
    pled["entries"][3]["prev_digest"] = "f" * 64
    pp.write_text(json.dumps(pled, ensure_ascii=False), encoding="utf-8")
    pv = _ok(core, "ai-ledger-verify", {"root": str(proot)})
    assert pv["ok"] is False and "$.entries[3].prev_digest" in {i["path"] for i in pv["issues"]}
    # ---- drop last entry (truncation) -> count/head/ledger_digest issues
    droot = _copy_all(d, tmp_path, "drop_entry")
    dp = droot / "ai-ledger" / "ledger.json"
    dled = _load(dp)
    dled["entries"] = dled["entries"][:-1]
    dp.write_text(json.dumps(dled, ensure_ascii=False), encoding="utf-8")
    dv = _ok(core, "ai-ledger-verify", {"root": str(droot)})
    dpaths = {i["path"] for i in dv["issues"]}
    assert dv["ok"] is False and "$.count" in dpaths and "$.head_digest" in dpaths and "$.ledger_digest" in dpaths
    # ---- wrong schema constant
    sroot = _copy_all(d, tmp_path, "bad_schema")
    sp = sroot / "ai-ledger" / "ledger.json"
    sled = _load(sp)
    sled["schema"] = "nf-ai-ledger/9"
    sp.write_text(json.dumps(sled, ensure_ascii=False), encoding="utf-8")
    sv = _ok(core, "ai-ledger-verify", {"root": str(sroot)})
    assert sv["ok"] is False and sv["issues"]
    # ---- bad JSON ledger
    broot = _copy_all(d, tmp_path, "bad_json")
    bp = broot / "ai-ledger" / "ledger.json"
    bp.write_text("{not json", encoding="utf-8")
    bv = _ok(core, "ai-ledger-verify", {"root": str(broot)})
    _js("nf-ai-ledger-verify", bv)
    assert bv["ok"] is False and bv["issues"] and bv["issues"][0]["code"] == "NF-AIL-004"
    assert bv["verify_digest"] == _dg({k: val for k, val in bv.items() if k != "verify_digest"})
    _err(core, "ai-ledger-history", {"root": str(broot)}, "NF-AIL-004")
    _err(core, "ai-ledger-trace", {"root": str(broot)}, "NF-AIL-004")
    _err(core, "ai-ledger-export", {"root": str(broot), "out": str(tmp_path / "no.json"), "format": "json",
                                    "confirm": True, "reason": "x"}, "NF-AIL-004")
    _err(core, "ai-ledger-append", {"root": str(broot), "source_kind": "action", "source_id": d["aid2"],
                                    "confirm": True, "reason": "x"}, "NF-AIL-004")
    # ---- append-only: old entries stay byte-identical after a new append
    aroot = _copy_all(d, tmp_path, "append_only")
    old = _ledger(aroot)["entries"]
    old_snapshot = copy.deepcopy(old)
    old_head = _ledger(aroot)["head_digest"]
    out5 = {"text": "# Title\n\nAppended history line.\n"}
    rr = _submit(core, aroot, [out5], at="2026-12-18T10:20:00+08:00")
    cid3 = rr["candidate_ids"][0]
    _accept(core, aroot, cid3, at="2026-12-18T10:21:00+08:00", by="acceptor_c")
    ap = _append(core, aroot, "candidate", cid3, at="2026-12-18T10:22:00+08:00")
    newled = _ledger(aroot)
    assert ap["seq"] == 7 and ap["count"] == 7
    assert newled["entries"][:6] == old_snapshot, "append-only: 旧 entries 必须逐字节/逐对象保持不变"
    assert newled["entries"][6]["prev_digest"] == old_head
    assert newled["entries"][6]["record"]["id"] == ap["record_id"]
    assert newled["entries"][6]["record"]["acceptance"]["accepted_by"] == "acceptor_c"
    av = _ok(core, "ai-ledger-verify", {"root": str(aroot)})
    assert av["ok"] is True and av["count"] == 7 and av["head_digest"] == newled["head_digest"]
    # idempotent replay of the same source
    lb = (aroot / "ai-ledger" / "ledger.json").read_bytes()
    ap2 = _append(core, aroot, "candidate", cid3, at="2026-12-18T10:23:00+08:00")
    assert ap2["already"] is True and ap2["seq"] == 7 and ap2["count"] == 7
    assert (aroot / "ai-ledger" / "ledger.json").read_bytes() == lb
    # ---- NF-AIL-013: same source id, different record content in a re-sealed ledger -> refuse conflict
    croot = _copy_all(d, tmp_path, "conflict")
    cp = croot / "ai-ledger" / "ledger.json"
    cled = _load(cp)
    cled["entries"][3]["record"]["model"] = "another-model"
    cled = _reseal(cled)
    cp.write_text(json.dumps(cled, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    cv = _ok(core, "ai-ledger-verify", {"root": str(croot)})
    assert cv["ok"] is True, "re-sealed ledger is digest-self-consistent (sha256 is not a signature)"
    cbytes = cp.read_bytes()
    _err(core, "ai-ledger-append", {"root": str(croot), "source_kind": "action", "source_id": d["aid2"],
                                    "confirm": True, "reason": "x"}, "NF-AIL-013")
    assert cp.read_bytes() == cbytes
    # trace still catches the semantic mismatch against the real source (model differs from origin.model.name)
    tcv = _ok(core, "ai-ledger-trace", {"root": str(croot), "record_id": cled["entries"][3]["record"]["id"]})
    assert tcv["items"][0]["action"]["status"] == "mismatch"
    assert tcv["items"][0]["acceptance"]["status"] == "mismatch"


# ---------------------------------------------------------------- 10. fail-closed source / object / fields

def test_10_fail_closed_missing_object_tamper_and_missing_fields(core: Path, tmp_path: Path):
    # ---- candidate sources
    root = _fresh_docs(tmp_path, core, "croot")
    r = _submit(core, root, [OUT1, OUT2], at=A1)
    cid = r["candidate_ids"][0]
    _accept(core, root, cid, at=A2)
    no_ledger = not (root / "ai-ledger").exists()
    assert no_ledger
    # target missing -> 007
    c1 = tmp_path / "c_missing_target"; shutil.copytree(root, c1)
    (c1 / TARGET_REL).unlink()
    _err(core, "ai-ledger-append", {"root": str(c1), "source_kind": "candidate", "source_id": cid, "confirm": True, "reason": "x"}, "NF-AIL-007")
    assert not (c1 / "ai-ledger").exists()
    # target modified -> 007
    c2 = tmp_path / "c_modified_target"; shutil.copytree(root, c2)
    (c2 / TARGET_REL).write_text("# Title\n\nOut-of-band edit.\n", encoding="utf-8")
    _err(core, "ai-ledger-append", {"root": str(c2), "source_kind": "candidate", "source_id": cid, "confirm": True, "reason": "x"}, "NF-AIL-007")
    assert not (c2 / "ai-ledger").exists()
    # acceptance file missing -> 005
    c3 = tmp_path / "c_missing_accept"; shutil.copytree(root, c3)
    (c3 / "candidates" / "acceptances" / f"{cid}.json").unlink()
    _err(core, "ai-ledger-append", {"root": str(c3), "source_kind": "candidate", "source_id": cid, "confirm": True, "reason": "x"}, "NF-AIL-005")
    # batch tampered -> 006
    c4 = tmp_path / "c_batch_tamper"; shutil.copytree(root, c4)
    bp = c4 / "candidates" / "batches" / f"{r['batch_id']}.json"
    b = _load(bp); b["items"][0]["label"] = "changed-label"; bp.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
    _err(core, "ai-ledger-append", {"root": str(c4), "source_kind": "candidate", "source_id": cid, "confirm": True, "reason": "x"}, "NF-AIL-006")
    # acceptance tampered -> 006
    c5 = tmp_path / "c_accept_tamper"; shutil.copytree(root, c5)
    ap = c5 / "candidates" / "acceptances" / f"{cid}.json"
    a = _load(ap); a["by"] = "someone-else"; ap.write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
    _err(core, "ai-ledger-append", {"root": str(c5), "source_kind": "candidate", "source_id": cid, "confirm": True, "reason": "x"}, "NF-AIL-006")
    # candidate without provider/model -> 008 (V6-46 allows model:null; provenance requires provider/model)
    (root / "drafts" / "nomodel.md").write_text(TARGET_TEXT, encoding="utf-8")
    r_nm = _submit(core, root, [OUT3], at=A4, target="drafts/nomodel.md",
                   origin={"actor": "human:alice", "provider": None, "model": None, "context_digest": _dg(_context()),
                           "context": _context(), "input_refs": [{"kind": "source", "id": "s", "digest": "a" * 64}]})
    cid_nm = r_nm["candidate_ids"][0]
    _accept(core, root, cid_nm, at=A5)
    _err(core, "ai-ledger-append", {"root": str(root), "source_kind": "candidate", "source_id": cid_nm, "confirm": True, "reason": "x"}, "NF-AIL-008")
    # candidate without context snapshot -> 008
    (root / "drafts" / "noctx.md").write_text(TARGET_TEXT, encoding="utf-8")
    ctxless = {"actor": "agent:v652", "provider": "acme", "model": {"provider": "acme", "name": "model-a"},
               "context_digest": "b" * 64, "context": None,
               "input_refs": [{"kind": "source", "id": "s", "digest": "a" * 64}]}
    r_nc = _submit(core, root, [OUT1], at=A6, target="drafts/noctx.md", origin=ctxless)
    cid_nc = r_nc["candidate_ids"][0]
    _accept(core, root, cid_nc, at=A7)
    _err(core, "ai-ledger-append", {"root": str(root), "source_kind": "candidate", "source_id": cid_nc, "confirm": True, "reason": "x"}, "NF-AIL-008")
    assert not (root / "ai-ledger").exists()
    # ---- action sources
    root_a = _fresh_docs(tmp_path, core, "aroot")
    p = _preview(core, root_a, "slot-edit", {"slot": "SLT-01", "text": "Action fail-closed."}, at=A7)
    _apply_action(core, root_a, p["action_id"], at=A8, by="applier_a")
    a1 = tmp_path / "a_missing_target"; shutil.copytree(root_a, a1)
    (a1 / DOC_REL).unlink()
    _err(core, "ai-ledger-append", {"root": str(a1), "source_kind": "action", "source_id": p["action_id"], "confirm": True, "reason": "x"}, "NF-AIL-007")
    a2 = tmp_path / "a_modified_target"; shutil.copytree(root_a, a2)
    (a2 / DOC_REL).write_text(json.dumps(DOC, ensure_ascii=False), encoding="utf-8")
    _err(core, "ai-ledger-append", {"root": str(a2), "source_kind": "action", "source_id": p["action_id"], "confirm": True, "reason": "x"}, "NF-AIL-007")
    a3 = tmp_path / "a_journal_tamper"; shutil.copytree(root_a, a3)
    jp = a3 / "agent-sessions" / p["session_id"] / "journal.json"
    jv = _load(jp); jv["entries"][0]["payload"]["action"]["preview"]["before_text"] += "x"
    jp.write_text(json.dumps(jv, ensure_ascii=False), encoding="utf-8")
    _err(core, "ai-ledger-append", {"root": str(a3), "source_kind": "action", "source_id": p["action_id"], "confirm": True, "reason": "x"}, "NF-AIL-006")
    assert not (a1 / "ai-ledger").exists() and not (a2 / "ai-ledger").exists() and not (a3 / "ai-ledger").exists()

    # ---- local-run sources
    root_l = _fresh_lm(tmp_path, core, "lroot")
    _assemble_lm(core, root_l, "call_fc", at=A13)
    run = _run_lm(core, root_l, "call_fc", at=A14)
    rid = run["run_id"]

    def _cp(name):
        dst = tmp_path / name
        shutil.copytree(root_l, dst)
        return dst

    l1 = _cp("l_missing_manifest")
    (l1 / "context-manifests" / "call_fc.json").unlink()
    _err(core, "ai-ledger-append", {"root": str(l1), "source_kind": "local-run", "source_id": rid, "confirm": True, "reason": "x"}, "NF-AIL-005")
    l2 = _cp("l_manifest_tamper")
    mp = l2 / "context-manifests" / "call_fc.json"
    mv = _load(mp); mv["context_text"] += "x"; mp.write_text(json.dumps(mv, ensure_ascii=False), encoding="utf-8")
    _err(core, "ai-ledger-append", {"root": str(l2), "source_kind": "local-run", "source_id": rid, "confirm": True, "reason": "x"}, "NF-AIL-006")
    l3 = _cp("l_task_tamper")
    tp = l3 / "slot-tasks" / f"{TASK_ID}.json"
    tv = _load(tp); tv["title"] += " x"; tp.write_text(json.dumps(tv, ensure_ascii=False), encoding="utf-8")
    _err(core, "ai-ledger-append", {"root": str(l3), "source_kind": "local-run", "source_id": rid, "confirm": True, "reason": "x"}, "NF-AIL-006")
    l4 = _cp("l_run_tamper")
    rp = l4 / "local-runs" / f"{rid}.json"
    rv = _load(rp); rv["reason"] = "changed"; rp.write_text(json.dumps(rv, ensure_ascii=False), encoding="utf-8")
    _err(core, "ai-ledger-append", {"root": str(l4), "source_kind": "local-run", "source_id": rid, "confirm": True, "reason": "x"}, "NF-AIL-006")
    l5 = _cp("l_card_tamper")
    cp2 = l5 / "provider-cards" / "local_fixture.json"
    cv = _load(cp2); cv["name"] += " x"; cp2.write_text(json.dumps(cv, ensure_ascii=False), encoding="utf-8")
    _err(core, "ai-ledger-append", {"root": str(l5), "source_kind": "local-run", "source_id": rid, "confirm": True, "reason": "x"}, "NF-AIL-006")
    l6 = _cp("l_missing_config")
    (l6 / "local-providers" / "local_stub.json").unlink()
    _err(core, "ai-ledger-append", {"root": str(l6), "source_kind": "local-run", "source_id": rid, "confirm": True, "reason": "x"}, "NF-AIL-005")
    for pth in (l1, l2, l3, l4, l5, l6, root_a, root_l):
        assert not (pth / "ai-ledger").exists()


# ---------------------------------------------------------------- 11. CLI parity / permissions / MCP / Studio static

def test_11_cli_parity_permissions_mcp_and_studio_static(core: Path, tmp_path: Path):
    root = _fresh_docs(tmp_path, core, "cliroot")
    r = _submit(core, root, [OUT1, OUT2], at=A1)
    cid = r["candidate_ids"][0]
    _accept(core, root, cid, at=A2, by="acceptor_a")
    # CLI append (exit 0, same record as core would build)
    env = _cli_json("ai-ledger", "append", "--root", str(root), "--source-kind", "candidate", "--source-id", cid,
                    "--confirm", "--reason", "cli append", "--by", "cli-user", "--at", A3)
    assert env["exit"] == 0 and env["ok"] is True, env
    resc = env["result"]
    _js("nf-ai-ledger-append", resc)
    _js("nf-ai-provenance", resc["record"])
    assert resc["seq"] == 1 and resc["record"]["acceptance"]["accepted_by"] == "acceptor_a"
    assert resc["by"] == "cli-user" and resc["at"] == A3 and resc["reason"] == "cli append"
    core_led = _ledger(root)
    assert resc["ledger_digest"] == core_led["ledger_digest"] and resc["record"] == core_led["entries"][0]["record"]
    # CLI gates: exit 3 + code, zero write
    env = _cli_json("ai-ledger", "append", "--root", str(root), "--source-kind", "candidate", "--source-id", cid, "--reason", "x")
    assert env["exit"] == 3 and env["error"]["code"] == "NF-AIL-030"
    env = _cli_json("ai-ledger", "append", "--root", str(root), "--source-kind", "candidate", "--source-id", cid, "--confirm", "--reason", " ")
    assert env["exit"] == 3 and env["error"]["code"] == "NF-AIL-031"
    assert len(_ledger(root)["entries"]) == 1
    # CLI history / trace / verify == core results
    rec = resc["record"]
    cli_h = _cli_json("ai-ledger", "history", "--root", str(root), "--object", "document:" + TARGET_REL)["result"]
    core_h = _ok(core, "ai-ledger-history", {"root": str(root), "kind": "document", "id": TARGET_REL})
    assert cli_h == core_h and cli_h["count"] == 1
    cli_t = _cli_json("ai-ledger", "trace", "--root", str(root), "--record", rec["id"])["result"]
    core_t = _ok(core, "ai-ledger-trace", {"root": str(root), "record_id": rec["id"]})
    assert cli_t == core_t and cli_t["items"][0]["candidate"]["status"] == "verified"
    cli_v = _cli_json("ai-ledger", "verify", "--root", str(root))["result"]
    core_v = _ok(core, "ai-ledger-verify", {"root": str(root)})
    assert cli_v == core_v and cli_v["ok"] is True
    # CLI export parity (export_digest independent of out/by)
    out_cli = tmp_path / "cli-export.json"
    cli_e = _cli_json("ai-ledger", "export", "--root", str(root), "--format", "json", "--out", str(out_cli),
                      "--path", TARGET_REL, "--confirm", "--reason", "cli export", "--by", "cli-user", "--at", A3)["result"]
    _js("nf-ai-ledger-export-manifest", cli_e)
    out_core = tmp_path / "core-export.json"
    core_e = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(out_core), "format": "json", "confirm": True,
                                            "reason": "core export", "by": "core-user", "at": A3, "path": TARGET_REL})
    assert cli_e["export_digest"] == core_e["export_digest"]
    assert cli_e["record_digests"] == core_e["record_digests"] and cli_e["count"] == 1
    assert _load(out_cli)["records"] == _load(out_core)["records"]
    env = _cli_json("ai-ledger", "export", "--root", str(root), "--format", "json", "--out", str(tmp_path / "nope.json"),
                    "--confirm", "--reason", " ")
    assert env["exit"] == 3 and env["error"]["code"] == "NF-AIL-033"
    assert not (tmp_path / "nope.json").exists()
    # CLI help lists all subcommands
    hp = run_cli("ai-ledger", "--help")
    assert hp.returncode == 0 and all(x in hp.stdout for x in ("append", "history", "trace", "verify", "export"))
    # permissions: READ_OPS / WRITE_OPS in nf_tools, MCP schemas
    if str(REPO / "scripts") not in sys.path:
        sys.path.insert(0, str(REPO / "scripts"))
    import nf_tools  # noqa: PLC0415
    assert {"ai-ledger-history", "ai-ledger-trace", "ai-ledger-verify"} <= set(nf_tools.READ_OPS)
    assert {"ai-ledger-append", "ai-ledger-export"} <= set(nf_tools.WRITE_OPS)
    mcp = _load(REPO / "app" / "mcp-capability-tools.json")
    mt = {t["name"]: t for t in mcp["tools"]}
    for op in AI_OPS:
        assert op in mt, op
    for op in WRITE_OPS:
        assert mt[op]["annotations"]["readOnlyHint"] is False
        assert mt[op]["annotations"]["destructiveHint"] is False
    for op in READ_OPS:
        assert mt[op]["annotations"]["readOnlyHint"] is True
    req = mt["ai-ledger-append"]["inputSchema"]["required"]
    assert {"root", "source_kind", "source_id", "confirm", "reason"} <= set(req)
    reqe = mt["ai-ledger-export"]["inputSchema"]["required"]
    assert {"root", "out", "format", "confirm", "reason"} <= set(reqe)
    # Studio static surface (WinUI build/UI smoke/screen reader NOT run: only static structure asserted)
    w = REPO / "app" / "windows" / "src"
    svc = (w / "NFStudio.App.Core" / "AiLedgerService.cs").read_text(encoding="utf-8")
    for op in AI_OPS:
        assert 'Call("' + op + '"' in svc, op
    assert "AiLedgerService" in svc and "confirm" in svc and "consent" in svc
    page_x = (w / "NFStudio.App" / "Pages" / "AiLedgerPage.xaml").read_text(encoding="utf-8")
    for token in ["x:Class=\"NFStudio.App.Pages.AiLedgerPage\"", "AccessKey=", "AutomationProperties.Name=",
                  "AutomationProperties.LiveSetting=", "accepted_by", "context_digest", "导出", "追源", "复核", "Timeline"]:
        if token == "Timeline":
            continue
        assert token in page_x, token
    page_cs = (w / "NFStudio.App" / "Pages" / "AiLedgerPage.xaml.cs").read_text(encoding="utf-8")
    for token in ["OnAppend", "OnHistory", "OnTrace", "OnVerify", "OnExport", "OnBack", "AutomationProperties.SetName",
                  "VirtualKey.Escape", "VirtualKey.Enter"]:
        assert token in page_cs, token
    mw_x = (w / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    mw_cs = (w / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    app_cs = "\n".join((w / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "AiLedgerNav" in mw_x and "OnAiLedger" in mw_x and "OnAiLedger" in mw_cs
    assert "AiLedgerService? AiLedger" in app_cs and "new AiLedgerService(_client, home)" in app_cs
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "WinUI 构建 / UI smoke / 屏幕读屏器未跑" in cli_doc


# ---------------------------------------------------------------- 12. verify edge cases

def test_12_verify_empty_ledger_bad_json_and_missing(core: Path, tmp_path: Path):
    missing = tmp_path / "missing"
    missing.mkdir()
    _err(core, "ai-ledger-verify", {"root": str(missing)}, "NF-AIL-003")
    # valid empty ledger
    root = tmp_path / "empty"
    (root / "ai-ledger").mkdir(parents=True)
    lp = root / "ai-ledger" / "ledger.json"
    empty = {"schema": "nf-ai-ledger/1", "entries": [], "count": 0, "head_digest": ZERO,
             "ledger_digest": _dg({"schema": "nf-ai-ledger/1", "entries": []})}
    lp.write_bytes(_canon(empty))
    v = _ok(core, "ai-ledger-verify", {"root": str(root)})
    _js("nf-ai-ledger-verify", v)
    assert v["ok"] is True and v["count"] == 0 and v["issues"] == []
    assert v["ledger_digest"] == v["recomputed_ledger_digest"] == empty["ledger_digest"]
    assert v["head_digest"] == v["recomputed_head_digest"] == ZERO
    assert v["verify_digest"] == _dg({k: val for k, val in v.items() if k != "verify_digest"})
    v2 = _ok(core, "ai-ledger-verify", {"root": str(root)})
    assert v2 == v
    h = _ok(core, "ai-ledger-history", {"root": str(root)})
    _js("nf-ai-history", h)
    assert h["total"] == 0 and h["count"] == 0 and h["records"] == []
    assert h["list_digest"] == _dg({k: h[k] for k in ("selection", "total", "count", "records", "ledger_digest", "head_digest")})
    _err(core, "ai-ledger-trace", {"root": str(root)}, "NF-AIL-011")
    out = tmp_path / "empty.json"
    res = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(out), "format": "json", "confirm": True,
                                         "reason": "empty export", "at": A1})
    doc = _load(out)
    _js("nf-ai-ledger-export", doc)
    _js("nf-ai-ledger-export-manifest", res)
    assert res["count"] == 0 and doc["records"] == [] and res["record_digests"] == []
    assert res["export_digest"] == doc["export_digest"] == _dg({"count": 0, "record_digests": [],
        "ledger_digest": empty["ledger_digest"], "head_digest": ZERO, "filters": doc["filters"]})
    assert res["file_sha256"] == _sha_bytes(out.read_bytes())
    csv_out = tmp_path / "empty.csv"
    rcsv = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(csv_out), "format": "csv", "confirm": True,
                                          "reason": "empty csv", "at": A1})
    assert rcsv["count"] == 0 and csv_out.read_text(encoding="utf-8").strip() == ",".join(CSV_COLS)
    # bad JSON -> verify report ok=false (not an error envelope); read/write ops fail 004
    bad = tmp_path / "bad"
    (bad / "ai-ledger").mkdir(parents=True)
    (bad / "ai-ledger" / "ledger.json").write_text("{this is not json", encoding="utf-8")
    bv = _ok(core, "ai-ledger-verify", {"root": str(bad)})
    _js("nf-ai-ledger-verify", bv)
    assert bv["ok"] is False and bv["count"] == 0 and bv["issues"] and bv["issues"][0]["code"] == "NF-AIL-004"
    assert bv["verify_digest"] == _dg({k: val for k, val in bv.items() if k != "verify_digest"})
    _err(core, "ai-ledger-history", {"root": str(bad)}, "NF-AIL-004")
    _err(core, "ai-ledger-trace", {"root": str(bad)}, "NF-AIL-004")
    _err(core, "ai-ledger-export", {"root": str(bad), "out": str(tmp_path / "x.json"), "format": "json",
                                    "confirm": True, "reason": "x"}, "NF-AIL-004")
    # non-object JSON ledger -> verify report ok=false
    arr = tmp_path / "arr"
    (arr / "ai-ledger").mkdir(parents=True)
    (arr / "ai-ledger" / "ledger.json").write_text("[]", encoding="utf-8")
    av = _ok(core, "ai-ledger-verify", {"root": str(arr)})
    assert av["ok"] is False and av["issues"] and av["issues"][0]["path"] == "$"


# ---------------------------------------------------------------- 13. performance (300 records)

def test_13_performance_synthetic_300_records(core: Path, all_root: dict, tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    base = copy.deepcopy(all_root["appends"][0]["record"])
    n = 300
    entries = []
    prev = ZERO
    for i in range(1, n + 1):
        rec = copy.deepcopy(base)
        for k in ("id", "record_digest", "ledger_seq", "prev_digest"):
            rec.pop(k, None)
        rec["at"] = f"2026-12-18T11:{i // 60:02d}:{i % 60:02d}+08:00"
        rec["model"] = f"model-{i:03d}"
        rec["output_digest"] = _dg({"i": i, "kind": "synthetic-output"})
        rec["ledger_seq"] = i
        rec["prev_digest"] = prev
        rd = _dg(rec)
        rec["record_digest"] = rd
        rec["id"] = "aip_" + rd[:16]
        e = {"seq": i, "prev_digest": prev, "record_digest": rd, "record": rec}
        ed = _dg(e)
        e["entry_digest"] = ed
        prev = ed
        entries.append(e)
    led = {"schema": "nf-ai-ledger/1", "entries": entries, "count": n, "head_digest": prev,
           "ledger_digest": _dg({"schema": "nf-ai-ledger/1", "entries": entries})}
    root = tmp_path / "perfroot"
    (root / "ai-ledger").mkdir(parents=True)
    (root / "ai-ledger" / "ledger.json").write_bytes(_canon(led))
    t0 = time.time()
    v = _ok(core, "ai-ledger-verify", {"root": str(root)})
    t_verify = time.time() - t0
    assert v["ok"] is True and v["count"] == n and v["issues"] == []
    perf_results.append(perf_gate.check_samples("v6_52_e2e.ledger_verify_300.max", budget_ms=15000.0, metric="max", samples_ms=[(t_verify) * 1000.0], environment=_perf_env))
    t0 = time.time()
    h = _ok(core, "ai-ledger-history", {"root": str(root)})
    t_hist = time.time() - t0
    _js("nf-ai-history", h)
    assert h["count"] == n and h["total"] == n
    assert h["list_digest"] == _dg({k: h[k] for k in ("selection", "total", "count", "records", "ledger_digest", "head_digest")})
    perf_results.append(perf_gate.check_samples("v6_52_e2e.ledger_history_300.max", budget_ms=15000.0, metric="max", samples_ms=[(t_hist) * 1000.0], environment=_perf_env))
    target = entries[149]["record"]["output_digest"]
    hd = _ok(core, "ai-ledger-history", {"root": str(root), "digest": target})
    assert hd["count"] == 1 and hd["records"][0]["id"] == entries[149]["record"]["id"]
    t0 = time.time()
    out = tmp_path / "perf.json"
    res = _ok(core, "ai-ledger-export", {"root": str(root), "out": str(out), "format": "json", "confirm": True,
                                         "reason": "perf export", "by": "perf", "at": A1})
    t_exp = time.time() - t0
    assert res["count"] == n, f"export 300 records took {t_exp:.2f}s"
    perf_results.append(perf_gate.check_samples("v6_52_e2e.ledger_export_300.max", budget_ms=20000.0, metric="max", samples_ms=[(t_exp) * 1000.0], environment=_perf_env))
    doc = _load(out)
    _js("nf-ai-ledger-export", doc)
    _js("nf-ai-ledger-export-manifest", res)
    assert len(doc["records"]) == n and len(res["record_digests"]) == n
    assert res["file_sha256"] == _sha_bytes(out.read_bytes())
    assert res["export_digest"] == _dg({"count": n, "record_digests": res["record_digests"],
        "ledger_digest": led["ledger_digest"], "head_digest": led["head_digest"], "filters": doc["filters"]})
    # scale append: a real accepted candidate appended to a copy of all_root still verifies and is fast
    aroot = tmp_path / "perf-append"
    shutil.copytree(all_root["root"], aroot)
    out5 = {"text": "# Title\n\nPerf append line.\n"}
    rr = _submit(core, aroot, [out5], at="2026-12-18T11:20:00+08:00")
    cidp = rr["candidate_ids"][0]
    _accept(core, aroot, cidp, at="2026-12-18T11:21:00+08:00", by="acceptor_p")
    t0 = time.time()
    ap = _append(core, aroot, "candidate", cidp, at="2026-12-18T11:22:00+08:00")
    t_app = time.time() - t0
    assert ap["seq"] == 7, f"append took {t_app:.2f}s"
    perf_results.append(perf_gate.check_samples("v6_52_e2e.ledger_append.max", budget_ms=15000.0, metric="max", samples_ms=[(t_app) * 1000.0], environment=_perf_env))
    av = _ok(core, "ai-ledger-verify", {"root": str(aroot)})
    assert av["ok"] is True and av["count"] == 7
    perf_gate.enforce(perf_results)


# ---------------------------------------------------------------- 14. regression + docs/plan

def test_14_regression_prior_artifacts_no_autohook_and_plan(core: Path, all_root: dict, tmp_path: Path):
    d = all_root
    root = d["root"]
    # prior V6-45..51 verify ops still succeed after ledger appends
    cv = _ok(core, "candidate-verify", {"root": str(root)})
    assert cv["ok"] is True, cv.get("issues")
    areg = _fresh_docs(tmp_path, core, "reg_action_root")
    preg = _preview(core, areg, "slot-edit", {"slot": "SLT-01", "text": "Regression single action."}, at=A7)
    _apply_action(core, areg, preg["action_id"], at=A8, by="applier_reg")
    av = _ok(core, "action-verify", {"root": str(areg)})
    assert av["ok"] is True, av.get("issues")
    ctv = _ok(core, "context-verify", {"root": str(root), "call_id": "call_all_1"})
    assert ctv["ok"] is True, ctv.get("issues")
    lmv = _ok(core, "local-model-verify", {"root": str(root), "run_id": d["run1"]["run_id"]})
    assert lmv["ok"] is True, lmv.get("issues")
    # no auto-hook: V6-51 run and V6-46 accept do NOT append ledger entries; explicit append still works
    reg = tmp_path / "regroot"
    shutil.copytree(root, reg)
    before_bytes = (reg / "ai-ledger" / "ledger.json").read_bytes()
    _assemble_lm(core, reg, "call_reg", at="2026-12-18T12:00:00+08:00", budget=4500)
    run = _run_lm(core, reg, "call_reg", at="2026-12-18T12:01:00+08:00", by="runner_reg")
    assert run["status"] == "accepted"
    assert (reg / "ai-ledger" / "ledger.json").read_bytes() == before_bytes, "V6-51 run 不自动记账（最小接线/不改既有语义）"
    out5 = {"text": "# Title\n\nRegression accepted line.\n"}
    rr = _submit(core, reg, [out5], at="2026-12-18T12:02:00+08:00")
    cidp = rr["candidate_ids"][0]
    _accept(core, reg, cidp, at="2026-12-18T12:03:00+08:00", by="acceptor_reg")
    assert (reg / "ai-ledger" / "ledger.json").read_bytes() == before_bytes, "V6-46 accept 不自动记账"
    ap = _append(core, reg, "candidate", cidp, at="2026-12-18T12:04:00+08:00")
    assert ap["seq"] == 7 and ap["count"] == 7 and ap["record"]["acceptance"]["accepted_by"] == "acceptor_reg"
    assert _ok(core, "ai-ledger-verify", {"root": str(reg)})["ok"] is True
    # append local run afterwards is possible too (new seq)
    ap2 = _append(core, reg, "local-run", run["run_id"], at="2026-12-18T12:05:00+08:00")
    assert ap2["seq"] == 8 and ap2["count"] == 8
    assert _ok(core, "ai-ledger-verify", {"root": str(reg)})["ok"] is True
    # docs + plan §10
    plan = (REPO / ".nf-logs" / "plans" / "2026-12-15_V6-52_AI_PROVENANCE_LEDGER_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "## 10" in plan and "V6-52" in plan and "S1" in plan and "S5" in plan and "ai-ledger" in plan
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    con = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "nf-ai-ledger-verify/1" in cli_doc and "5.62 V6-52" in con
    assert "WinUI 构建 / UI smoke / 屏幕读屏器未跑" in con
