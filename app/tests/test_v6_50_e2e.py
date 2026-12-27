"""V6-50 供应商能力卡 / 模型无关路由（nf-provider-capability/1 · nf-routing-request/1 · nf-route-plan/1 ·
nf-provider-list/1 · nf-provider-validate/1 · nf-route-list/1 · nf-route-verify/1 · nf-provider-needs-attachment/1）S1–S5 e2e。

覆盖 14 道：
1 schema/fixtures/registry/error codes/docs/生成物新鲜度；2 本地/在线候选永远全部可见（含不合格）；
3 缺能力 + 未知 need/provider 名拒绝；4 上下文上限不足/边界；5 隐私四档；6 离线；7 成本上限；
8 无合格 chosen=null 不静默 fallback + 空能力卡目录；9 候选理由/确定性评分/并列决胜/chosen why；
10 plan_digest/needs_digest/catalog_digest 复算 + 同 needs 不同来源同摘要；
11 换 provider 不改 task/recipe 做法与摘要；12 task/recipe provider_needs 挂接（confirm/reason/新版本/recipe 写回/route-plan 读回）；
13 篡改/被改能力卡 blocked/旧计划 stale/route-verify/计划被改；14 CLI parity/consent 矩阵/Studio 静态/性能/既有回归。

运行：python -X utf8 -m pytest app/tests/test_v6_50_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures"
RFIX = FIX / "provider-routing"
SCHEMA_FIX = FIX / "schema"
RT_SCHEMAS = [
    "nf-provider-capability", "nf-routing-request", "nf-provider-list", "nf-provider-validate",
    "nf-route-plan", "nf-route-list", "nf-route-verify", "nf-provider-needs-attachment",
]
RT_OPS = [
    "provider-card-save", "provider-card-show", "provider-card-list", "provider-card-validate",
    "route-plan", "route-save", "route-show", "route-list", "route-verify", "provider-needs-attach",
]
READ_OPS = ["provider-card-show", "provider-card-list", "provider-card-validate", "route-plan", "route-show", "route-list", "route-verify"]
WRITE_OPS = ["provider-card-save", "route-save", "provider-needs-attach"]
AT = "2026-12-18T03:55:00+08:00"
AT2 = "2026-12-18T03:56:00+08:00"
BASE_TASK_ID = "st_2cc2f34943b00f10"
BASE_TASK_DIGEST = "2cc2f34943b00f106d9298a0a464ba2d81deaf54ece92c86dff3b8b212be8156"
BASE_CTX_DIGEST = "bbc78de52bf5ae4c1f09c9ff05466a6200ad138e4dcc2d4c77c383fb1cec5be9"
PLAN_DIGEST_FIELDS = [
    "schema", "needs", "needs_digest", "scoring", "catalog_digest", "candidates", "chosen",
    "routable", "blocked", "candidate_count", "eligible_count", "local_count", "online_count",
    "invalid_providers", "summary",
]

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


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"), str(env.get("result"))[:500])
    return env["result"]


def _err(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and isinstance(env.get("error"), dict), (op, env)
    assert env["error"].get("code") and env["error"].get("message") and env["error"].get("fix"), (op, env["error"])
    return env


def _fresh_root(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(RFIX / "root", root)
    return root


def _needs(name: str) -> dict:
    return json.loads((RFIX / f"{name}.json").read_text(encoding="utf-8"))


def _norm_needs(d: dict) -> dict:
    o = dict(d)
    o["required_capabilities"] = sorted(o.get("required_capabilities") or [])
    o.setdefault("requires_offline", False)
    o.setdefault("max_cost", None)
    return o


def _base_task() -> dict:
    return json.loads((RFIX / "task.json").read_text(encoding="utf-8"))


def _create_base_task(core: Path, root: Path) -> str:
    r = _ok(core, "slot-task-create", {"root": str(root), "task": _base_task(), "confirm": True, "reason": "v6-50 base", "at": AT, "by": "v6-50"})
    assert r["task_id"] == BASE_TASK_ID and r["task_digest"] == BASE_TASK_DIGEST
    return r["task_id"]


def _attach_task(core: Path, root: Path, task_id: str, needs: dict, confirm: bool = True, reason: str = "v6-50 attach", at: str = AT2) -> dict:
    req: dict = {"root": str(root), "target": "task", "task_id": task_id, "needs": needs, "confirm": confirm, "reason": reason, "by": "v6-50", "at": at}
    return _ok(core, "provider-needs-attach", req)


def _attach_recipe(core: Path, root: Path, needs: dict, rel: str = "recipes/rcp-routing-demo.json", confirm: bool = True, reason: str = "v6-50 recipe", at: str = AT2) -> dict:
    return _ok(core, "provider-needs-attach", {"root": str(root), "target": "recipe", "recipe_path": rel, "needs": needs, "confirm": confirm, "reason": reason, "by": "v6-50", "at": at})


def _card(core: Path, root: Path, cid: str) -> dict:
    return _ok(core, "provider-card-show", {"root": str(root), "provider_id": cid})


def _by(cand: list, pid: str) -> dict:
    return [c for c in cand if c["provider_id"] == pid][0]


def _missing(cand: dict) -> set:
    return {(m["need"], m["value"]) for m in cand["missing"]}


# ---------------------------------------------------------------- 1. schema / registry / docs / freshness

def test_01_schema_fixtures_registry_docs_and_freshness(core: Path):
    stems = sorted(p.name[: -len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383, len(stems)
    for name in RT_SCHEMAS:
        jsonschema.Draft202012Validator.check_schema(_schema(name))
        assert list((SCHEMA_FIX / "valid" / name).glob("*.json")), f"{name} 缺正样例"
        assert len(list((SCHEMA_FIX / "invalid" / name).glob("*.json"))) >= 2, f"{name} 反样例不足 2"
        for p in sorted((SCHEMA_FIX / "valid" / name).glob("*.json")):
            _js(name, json.loads(p.read_text(encoding="utf-8")))
    # fixture root cards / needs / request schema valid
    for p in sorted((RFIX / "root" / "provider-cards").glob("*.json")):
        _js("nf-provider-capability", json.loads(p.read_text(encoding="utf-8")))
    _js("nf-routing-request", json.loads((RFIX / "request.json").read_text(encoding="utf-8")))
    for n in ["needs_text_local.json", "needs_online_pro.json", "needs_impossible.json", "needs_any_text.json"]:
        _js("nf-routing-request", {"schema": "nf-routing-request/1", "needs": json.loads((RFIX / n).read_text(encoding="utf-8"))})
    # error codes registered with valid exits
    ec = {row["code"]: row for row in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for code in ["NF-RTE-001", "NF-RTE-002", "NF-RTE-003", "NF-RTE-004", "NF-RTE-010", "NF-RTE-014", "NF-RTE-020", "NF-RTE-021", "NF-RTE-022", "NF-RTE-032", "NF-RTE-033", "NF-RTE-040"]:
        assert code in ec and ec[code]["exit"] in (1, 2, 3, 4), code
    # registry same digest via core; read vs write annotations; golden examples schema-valid
    reg = _ok(core, "capability-registry", {})
    on_disk = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert reg["registry_digest"] == on_disk["registry_digest"]
    by = {e["name"]: e for e in reg["entries"]}
    for n in RT_OPS:
        assert n in by, n
    for n in READ_OPS:
        e = by[n]
        assert e["annotations"]["readOnlyHint"] is True and e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, n
    for n in WRITE_OPS:
        e = by[n]
        assert e["annotations"]["readOnlyHint"] is False and e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True, n
        assert e["examples"] and any("output" in x for x in e["examples"]), n
        for ex in e["examples"]:
            jsonschema.Draft202012Validator(e["input_schema"]).validate(ex["input"])
            jsonschema.Draft202012Validator(e["output_schema"]).validate(ex["output"])
    tools = {o["name"]: o for o in json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]}
    for n in READ_OPS:
        assert tools[n]["side_effect"] == "none", n
    for n in WRITE_OPS:
        assert tools[n]["side_effect"] == "fs_write" and tools[n]["documented"] is True, n
    cli = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    con = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    for n in RT_OPS:
        assert ("| " + chr(96) + n + chr(96) + " |") in cli, n
    assert "## 46. " in cli and "V6-50" in con and "nf-provider-capability/1" in con
    for script in ("nf_tools.py", "nf_capabilities.py", "agent_tools.py"):
        p = subprocess.run(["python", "-X", "utf8", str(REPO / "scripts" / script), "--check"], cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", timeout=300)
        assert p.returncode == 0, script + ": " + p.stdout[-800:] + p.stderr[-400:]


# ---------------------------------------------------------------- 2. local/online always visible

def test_02_local_and_online_always_visible(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    needs = _needs("needs_text_local")
    plan = _ok(core, "route-plan", {"root": str(root), "needs": needs})
    _js("nf-route-plan", plan)
    assert plan["candidate_count"] == 4 and plan["local_count"] == 2 and plan["online_count"] == 2
    kinds = {c["provider_id"]: c["kind"] for c in plan["candidates"]}
    assert kinds == {"local_ollama_mini": "local", "local_ollama_qwen": "local", "online_cheap": "online", "online_cloud_pro": "online"}
    assert len(plan["candidates"]) == 4
    assert plan["chosen"]["provider_id"] == "local_ollama_qwen" and plan["chosen"]["kind"] == "local"
    # 不合格的 online 候选仍然出现（不是只列 eligible）
    for pid in ["online_cheap", "online_cloud_pro"]:
        c = _by(plan["candidates"], pid)
        assert c["eligible"] is False and c["missing"] and c["why"].startswith("不合格")
        assert c["chosen"] is False
    # 换 online 需求：本地不合格也仍然全部出现
    plan2 = _ok(core, "route-plan", {"root": str(root), "needs": _needs("needs_online_pro")})
    _js("nf-route-plan", plan2)
    assert plan2["candidate_count"] == 4 and plan2["local_count"] == 2 and plan2["online_count"] == 2
    assert len(plan2["candidates"]) == 4
    assert plan2["chosen"]["provider_id"] == "online_cloud_pro" and plan2["chosen"]["kind"] == "online"
    for pid in ["local_ollama_mini", "local_ollama_qwen"]:
        c = _by(plan2["candidates"], pid)
        assert c["eligible"] is False and ("capability", "vision") in _missing(c)
    # 每个候选都带完整能力卡字段（能力/上下文/成本/隐私/离线）
    for c in plan["candidates"]:
        for k in ["provider_id", "name", "kind", "capabilities", "context_limit", "cost", "privacy_level", "offline", "availability", "limits", "stats", "provider_digest", "eligible", "met", "missing", "score", "why", "chosen"]:
            assert k in c, (c["provider_id"], k)
        assert c["cost"]["unit"] == "usd_per_1k_tokens"
    # provider-card-list 也列全部 local+online
    lst = _ok(core, "provider-card-list", {"root": str(root)})
    _js("nf-provider-list", lst)
    assert lst["count"] == 4 and lst["local_count"] == 2 and lst["online_count"] == 2 and {p["kind"] for p in lst["providers"]} == {"local", "online"}


# ---------------------------------------------------------------- 3. capability missing / unknown need

def test_03_capability_missing_and_unknown_need(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    plan = _ok(core, "route-plan", {"root": str(root), "needs": _needs("needs_impossible")})
    _js("nf-route-plan", plan)
    q = _by(plan["candidates"], "local_ollama_qwen")
    caps_missing = [m for m in q["missing"] if m["need"] == "capability"]
    assert [(m["value"], m["required"], m["actual"]) for m in caps_missing] == [("audio", True, False), ("vision", True, False)]
    assert all("缺能力" in m["message"] and m["value"] in m["message"] for m in caps_missing)
    assert all(m["required"] is True and m["actual"] is False for m in caps_missing)
    assert ("capability", "text") not in _missing(q) and any(m["need"] == "capability" and m["value"] == "text" for m in q["met"])
    # unknown capability is a need, not an error: everyone misses it -> no silent fallback
    unk = {"required_capabilities": ["text", "quantum_tunneling"], "min_context_tokens": 100, "min_privacy_level": "public"}
    p2 = _ok(core, "route-plan", {"root": str(root), "needs": unk})
    assert p2["chosen"] is None and p2["routable"] is False
    assert all(("capability", "quantum_tunneling") in _missing(c) for c in p2["candidates"])
    # unknown need / provider name / model name / duplicate capability -> NF-RTE-003 zero write
    for bad in [
        {"required_capabilities": ["text"], "min_context_tokens": 1, "min_privacy_level": "public", "provider": "online_cloud_pro"},
        {"required_capabilities": ["text"], "min_context_tokens": 1, "min_privacy_level": "public", "model": "gpt"},
        {"required_capabilities": ["text"], "min_context_tokens": 1, "min_privacy_level": "public", "gpu": True},
        {"required_capabilities": ["text", "text"], "min_context_tokens": 1, "min_privacy_level": "public"},
        {"required_capabilities": ["text"], "min_context_tokens": -1, "min_privacy_level": "public"},
    ]:
        before = sorted((root / "route-plans").glob("*.json"))
        e = _err(core, "route-plan", {"root": str(root), "needs": bad})
        assert e["error"]["code"] == "NF-RTE-003", (bad, e["error"])
        assert sorted((root / "route-plans").glob("*.json")) == before


# ---------------------------------------------------------------- 4. context limit

def test_04_context_limit_missing_and_boundary(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    needs = {"required_capabilities": ["text"], "min_context_tokens": 9000, "min_privacy_level": "public"}
    plan = _ok(core, "route-plan", {"root": str(root), "needs": needs})
    _js("nf-route-plan", plan)
    q = _by(plan["candidates"], "local_ollama_qwen")
    cm = [m for m in q["missing"] if m["need"] == "context"][0]
    assert cm["value"] == "min_context_tokens" and cm["required"] == 9000 and cm["actual"] == 8192
    assert "上下文上限不足" in cm["message"] and "8192" in cm["message"] and "9000" in cm["message"]
    assert ("context", "min_context_tokens") in _missing(_by(plan["candidates"], "local_ollama_mini"))
    assert _by(plan["candidates"], "online_cloud_pro")["eligible"] is True
    assert _by(plan["candidates"], "online_cheap")["eligible"] is True
    assert plan["chosen"]["provider_id"] == "online_cloud_pro"  # 128000 headroom wins
    # boundary: context_limit == min_context_tokens is met
    exact = {"required_capabilities": ["text", "json_schema"], "min_context_tokens": 8192, "min_privacy_level": "local_only", "requires_offline": True, "max_cost": 0}
    p2 = _ok(core, "route-plan", {"root": str(root), "needs": exact})
    cq = _by(p2["candidates"], "local_ollama_qwen")
    assert cq["eligible"] is True and cq["missing"] == []
    assert any(m["need"] == "context" and m["required"] == 8192 and m["actual"] == 8192 for m in cq["met"])
    assert p2["chosen"]["provider_id"] == "local_ollama_qwen"
    # over boundary by one -> missing
    over = dict(exact, min_context_tokens=8193)
    p3 = _ok(core, "route-plan", {"root": str(root), "needs": over})
    cq3 = _by(p3["candidates"], "local_ollama_qwen")
    assert cq3["eligible"] is False
    assert [m for m in cq3["missing"] if m["need"] == "context"][0]["required"] == 8193
    assert p3["chosen"] is None


# ---------------------------------------------------------------- 5. privacy

def test_05_privacy_levels(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    needs = {"required_capabilities": ["text"], "min_context_tokens": 1000, "min_privacy_level": "private"}
    plan = _ok(core, "route-plan", {"root": str(root), "needs": needs})
    assert _by(plan["candidates"], "local_ollama_qwen")["eligible"] is True
    assert _by(plan["candidates"], "local_ollama_mini")["eligible"] is True
    for pid, actual in [("online_cloud_pro", "organization"), ("online_cheap", "public")]:
        c = _by(plan["candidates"], pid)
        pm = [m for m in c["missing"] if m["need"] == "privacy"][0]
        assert pm["value"] == "min_privacy_level" and pm["required"] == "private" and pm["actual"] == actual
        assert "隐私级别不足" in pm["message"]
        assert c["eligible"] is False
    assert plan["chosen"]["provider_id"] == "local_ollama_qwen"
    # local_only minimum excludes both online cards; local cards remain eligible (local_only >= local_only)
    p2 = _ok(core, "route-plan", {"root": str(root), "needs": dict(needs, min_privacy_level="local_only")})
    assert _by(p2["candidates"], "local_ollama_qwen")["eligible"] is True
    for pid in ["online_cloud_pro", "online_cheap"]:
        c = _by(p2["candidates"], pid)
        assert c["eligible"] is False and ("privacy", "min_privacy_level") in _missing(c)
        pm = [m for m in c["missing"] if m["need"] == "privacy"][0]
        assert pm["required"] == "local_only"
    # public minimum: everyone passes privacy; no privacy missing
    p3 = _ok(core, "route-plan", {"root": str(root), "needs": dict(needs, min_privacy_level="public")})
    assert all(("privacy", "min_privacy_level") not in _missing(c) for c in p3["candidates"])
    # unknown privacy level rejected
    e = _err(core, "route-plan", {"root": str(root), "needs": dict(needs, min_privacy_level="secret")})
    assert e["error"]["code"] == "NF-RTE-003"


# ---------------------------------------------------------------- 6. offline

def test_06_offline_requirement(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    base = {"required_capabilities": ["text"], "min_context_tokens": 1000, "min_privacy_level": "public"}
    plan = _ok(core, "route-plan", {"root": str(root), "needs": dict(base, requires_offline=True)})
    for pid in ["online_cloud_pro", "online_cheap"]:
        c = _by(plan["candidates"], pid)
        om = [m for m in c["missing"] if m["need"] == "offline"][0]
        assert om["value"] == "requires_offline" and om["required"] is True and om["actual"] is False
        assert "不能离线运行" in om["message"]
        assert c["offline"] is False and c["eligible"] is False
    for pid in ["local_ollama_qwen", "local_ollama_mini"]:
        c = _by(plan["candidates"], pid)
        assert c["offline"] is True and c["eligible"] is True
        assert ("offline", "requires_offline") not in _missing(c)
    assert plan["chosen"]["provider_id"] == "local_ollama_qwen"
    # requires_offline=false: online eligible; no offline missing anywhere
    p2 = _ok(core, "route-plan", {"root": str(root), "needs": dict(base, requires_offline=False)})
    for c in p2["candidates"]:
        assert ("offline", "requires_offline") not in _missing(c)
    assert _by(p2["candidates"], "online_cloud_pro")["eligible"] is True and _by(p2["candidates"], "online_cheap")["eligible"] is True
    # omitted requires_offline -> normalized false
    p3 = _ok(core, "route-plan", {"root": str(root), "needs": base})
    assert p3["needs"]["requires_offline"] is False
    assert p3["plan_digest"] == p2["plan_digest"]


# ---------------------------------------------------------------- 7. cost

def test_07_cost_limit(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    base = {"required_capabilities": ["text"], "min_context_tokens": 1000, "min_privacy_level": "public"}
    plan = _ok(core, "route-plan", {"root": str(root), "needs": dict(base, max_cost=0)})
    for pid, actual in [("online_cheap", 1), ("online_cloud_pro", 5)]:
        c = _by(plan["candidates"], pid)
        cm = [m for m in c["missing"] if m["need"] == "cost"][0]
        assert cm["value"] == "max_cost" and cm["required"] == 0 and cm["actual"] == actual
        assert "成本超预算" in cm["message"]
        assert c["eligible"] is False
    assert _by(plan["candidates"], "local_ollama_qwen")["eligible"] is True
    assert plan["chosen"]["provider_id"] == "local_ollama_qwen"
    # max_cost=1 -> online_cheap becomes eligible (cost 1 <= 1), online_pro still missing cost
    p2 = _ok(core, "route-plan", {"root": str(root), "needs": dict(base, max_cost=1)})
    assert _by(p2["candidates"], "online_cheap")["eligible"] is True
    cp = _by(p2["candidates"], "online_cloud_pro")
    assert cp["eligible"] is False and [m for m in cp["missing"] if m["need"] == "cost"][0]["actual"] == 5
    # max_cost=4 -> still online_pro missing, online_cheap eligible
    p3 = _ok(core, "route-plan", {"root": str(root), "needs": dict(base, max_cost=4)})
    assert _by(p3["candidates"], "online_cheap")["eligible"] is True
    assert _by(p3["candidates"], "online_cloud_pro")["eligible"] is False
    # omitted max_cost/null -> no cost missing entries; all eligible
    p4 = _ok(core, "route-plan", {"root": str(root), "needs": base})
    assert p4["needs"]["max_cost"] is None
    assert all(("cost", "max_cost") not in _missing(c) for c in p4["candidates"])
    assert all(c["eligible"] is True for c in p4["candidates"])


# ---------------------------------------------------------------- 8. no eligible / empty catalog / no silent fallback

def test_08_no_eligible_chosen_null_and_no_silent_fallback(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    plan = _ok(core, "route-plan", {"root": str(root), "needs": _needs("needs_impossible")})
    _js("nf-route-plan", plan)
    assert plan["chosen"] is None and plan["routable"] is False and plan["blocked"] is False
    assert plan["eligible_count"] == 0 and plan["candidate_count"] == 4 and len(plan["candidates"]) == 4
    assert all(c["eligible"] is False and c["chosen"] is False and c["missing"] for c in plan["candidates"])
    assert all(c["why"].startswith("不合格：") for c in plan["candidates"])
    assert "chosen=null" in plan["summary"] and "无合格 provider" in plan["summary"]
    # still saves a plan with chosen=null (explicit no-route); never silently picks
    saved = _ok(core, "route-save", {"root": str(root), "needs": _needs("needs_impossible")})
    _js("nf-route-plan", saved)
    assert saved["chosen"] is None and saved["routable"] is False and saved["id"] == "rp_" + saved["plan_digest"][:16]
    assert (root / "route-plans" / (saved["id"] + ".json")).is_file()
    shown = _ok(core, "route-show", {"root": str(root), "plan_id": saved["id"]})
    assert shown == saved
    # empty provider-cards dir: candidates=[], chosen=null, routable=false
    empty = tmp_path / "empty_root"; empty.mkdir()
    p0 = _ok(core, "route-plan", {"root": str(empty), "needs": _needs("needs_text_local")})
    _js("nf-route-plan", p0)
    assert p0["candidates"] == [] and p0["chosen"] is None and p0["routable"] is False and p0["candidate_count"] == 0
    assert "无 provider 能力卡" in p0["summary"]
    lst = _ok(core, "provider-card-list", {"root": str(empty)})
    assert lst == {"schema": "nf-provider-list/1", "count": 0, "local_count": 0, "online_count": 0, "providers": [], "invalid": [], "list_digest": _digest({"providers": [], "invalid": []})}


# ---------------------------------------------------------------- 9. reasons / score / chosen

def test_09_route_reason_score_and_selection(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    plan = _ok(core, "route-plan", {"root": str(root), "needs": _needs("needs_any_text")})
    _js("nf-route-plan", plan)
    assert all(c["eligible"] is True for c in plan["candidates"])
    assert plan["chosen"] == {"provider_id": "local_ollama_qwen", "name": _card(core, root, "local_ollama_qwen")["name"], "kind": "local",
                              "provider_digest": _card(core, root, "local_ollama_qwen")["provider_digest"], "score": 157}
    scores = {c["provider_id"]: c["score"] for c in plan["candidates"]}
    assert scores == {"local_ollama_mini": 153, "local_ollama_qwen": 157, "online_cheap": 114, "online_cloud_pro": 125}
    cq = _by(plan["candidates"], "local_ollama_qwen")
    assert cq["chosen"] is True and cq["why"].startswith("合格且被选中") and "score=157" in cq["why"]
    assert _by(plan["candidates"], "online_cloud_pro")["why"].startswith("合格但未选中") and "local_ollama_qwen" in _by(plan["candidates"], "online_cloud_pro")["why"]
    assert "availability=degraded" in _by(plan["candidates"], "online_cheap")["why"] and "已扣 5 分" in _by(plan["candidates"], "online_cheap")["why"]
    # tie-break: two identical cards -> provider_id ascending wins; cheaper cost wins before id
    r2 = tmp_path / "tie_root"; (r2 / "provider-cards").mkdir(parents=True)
    def card(cid, cost=0, ctx=10000):
        return {"schema": "nf-provider-capability/1", "id": cid, "name": cid, "kind": "local", "capabilities": ["text"],
                "context_limit": ctx, "cost": {"amount": cost, "unit": "usd_per_1k_tokens"}, "privacy_level": "local_only", "offline": True}
    for cid, cost in [("tie_b", 0), ("tie_a", 0), ("cheap", 1), ("costly", 0)]:
        _ok(core, "provider-card-save", {"root": str(r2), "card": card(cid, cost)})
    # costly/costly_extra to make cheaper win: costly cost 0 too, so tie by id among 0-cost; create a cost=1 one to test cost order
    p2 = _ok(core, "route-plan", {"root": str(r2), "needs": {"required_capabilities": ["text"], "min_context_tokens": 1000, "min_privacy_level": "public"}})
    # costly(0), tie_a(0), tie_b(0) have same score -> provider_id ascending wins ("costly" < "tie_a" < "tie_b"); cheap(1) lower score
    assert p2["chosen"]["provider_id"] == "costly", p2["chosen"]
    assert _by(p2["candidates"], "cheap")["score"] < _by(p2["candidates"], "costly")["score"]
    # more context headroom -> same need but larger context gives higher score
    _ok(core, "provider-card-save", {"root": str(r2), "card": card("tie_wide", 0, 20000)})
    p3 = _ok(core, "route-plan", {"root": str(r2), "needs": {"required_capabilities": ["text"], "min_context_tokens": 1000, "min_privacy_level": "public"}})
    assert p3["chosen"]["provider_id"] == "tie_wide" and p3["chosen"]["score"] > p2["chosen"]["score"]


# ---------------------------------------------------------------- 10. determinism / digests

def test_10_determinism_and_digests(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    needs = _needs("needs_text_local")
    p1 = _ok(core, "route-plan", {"root": str(root), "needs": needs})
    p2 = _ok(core, "route-plan", {"root": str(root), "needs": copy.deepcopy(needs)})
    assert p1 == p2
    assert p1["plan_digest"] == _digest({k: p1[k] for k in PLAN_DIGEST_FIELDS})
    assert p1["id"] == "rp_" + p1["plan_digest"][:16]
    assert p1["needs_digest"] == _digest(_norm_needs(needs))
    assert p1["needs"] == _norm_needs(needs)
    # catalog_digest recompute
    entries = []
    for f in sorted((root / "provider-cards").glob("*.json")):
        c = json.loads(f.read_text(encoding="utf-8"))
        entries.append({"provider_id": c["id"], "provider_digest": c["provider_digest"]})
    assert p1["catalog_digest"] == _digest({"providers": entries})
    # request_digest recompute; request id derives from needs digest; same plan digest as --needs
    req = json.loads((RFIX / "request.json").read_text(encoding="utf-8"))
    assert req["id"] == "rr_" + _digest(_norm_needs(req["needs"]))[:16]
    assert req["request_digest"] == _digest({k: v for k, v in req.items() if k != "request_digest"})
    pr = _ok(core, "route-plan", {"root": str(root), "request": req})
    assert pr["plan_digest"] == p1["plan_digest"] and pr["id"] == p1["id"] and pr["source"] == {"kind": "request", "id": req["id"]}
    # via task + recipe after attaching the same needs -> same plan digest (source excluded from digest)
    base = _create_base_task(core, root)
    att = _attach_task(core, root, base, needs)
    pt = _ok(core, "route-plan", {"root": str(root), "task_id": att["target_id"]})
    assert pt["plan_digest"] == p1["plan_digest"] and pt["source"] == {"kind": "task", "id": att["target_id"]}
    _attach_recipe(core, root, needs)
    prec = _ok(core, "route-plan", {"root": str(root), "recipe_path": "recipes/rcp-routing-demo.json"})
    assert prec["plan_digest"] == p1["plan_digest"] and prec["source"] == {"kind": "recipe", "path": "recipes/rcp-routing-demo.json"}
    # different needs -> different digest
    p_other = _ok(core, "route-plan", {"root": str(root), "needs": _needs("needs_online_pro")})
    assert p_other["plan_digest"] != p1["plan_digest"] and p_other["id"] != p1["id"]
    # plan digest covers candidates/chosen/missing/reason: changing a field without digest recompute is detected
    tampered = copy.deepcopy(p1)
    tampered["candidates"][0]["why"] = "TAMPER"
    assert tampered["plan_digest"] != _digest({k: tampered[k] for k in PLAN_DIGEST_FIELDS})
    # explicit declared wrong digest on request -> NF-RTE-014; wrong id -> NF-RTE-014
    bad = copy.deepcopy(req); bad["request_digest"] = "0" * 64
    e = _err(core, "route-plan", {"root": str(root), "request": bad}); assert e["error"]["code"] == "NF-RTE-014"
    bad2 = copy.deepcopy(req); bad2["id"] = "rr_" + "0" * 16
    e = _err(core, "route-plan", {"root": str(root), "request": bad2}); assert e["error"]["code"] == "NF-RTE-014"


# ---------------------------------------------------------------- 11. swap provider does not change task/recipe

def test_11_swap_provider_does_not_change_task_or_recipe(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    needs = _needs("needs_text_local")
    base = _create_base_task(core, root)
    att = _attach_task(core, root, base, needs)
    tid = att["target_id"]
    task_file = root / "slot-tasks" / (tid + ".json")
    recipe_file = root / "recipes" / "rcp-routing-demo.json"
    recipe_before = recipe_file.read_bytes()
    task_before = task_file.read_bytes()
    p_before = _ok(core, "route-plan", {"root": str(root), "task_id": tid})
    assert p_before["chosen"]["provider_id"] == "local_ollama_qwen"
    assert p_before["chosen"]["kind"] == "local"
    # add another provider with identical capabilities/privacy/offline/cost but larger context -> becomes chosen
    new_card = {
        "schema": "nf-provider-capability/1", "id": "local_ollama_qwen_xl", "name": "本地 Qwen XL", "kind": "local",
        "capabilities": ["text", "json_schema"], "context_limit": 16384,
        "cost": {"amount": 0, "unit": "usd_per_1k_tokens"}, "privacy_level": "local_only", "offline": True,
    }
    saved = _ok(core, "provider-card-save", {"root": str(root), "card": new_card})
    _js("nf-provider-capability", saved)
    p_after = _ok(core, "route-plan", {"root": str(root), "task_id": tid})
    assert p_after["chosen"]["provider_id"] == "local_ollama_qwen_xl" and p_after["chosen"]["kind"] == "local"
    assert p_after["chosen"]["provider_id"] != p_before["chosen"]["provider_id"]
    assert p_after["plan_digest"] != p_before["plan_digest"]
    # task contract and recipe bytes/digests unchanged by provider swap
    assert task_file.read_bytes() == task_before
    assert recipe_file.read_bytes() == recipe_before
    t_show = _ok(core, "slot-task-show", {"root": str(root), "task_id": tid})
    assert t_show["task"]["task_digest"] == att["target_digest"] and t_show["task"]["provider_needs"] == _norm_needs(needs)
    assert t_show["task"]["task_digest"] == _digest({k: t_show["task"][k] for k in ["schema", "title", "slot", "input_refs", "context_refs", "output_schema", "constraints", "acceptance", "constraint_packs", "provider_needs"] if k in t_show["task"]})
    assert t_show["task"]["provider_needs"] == _norm_needs(needs)
    # attach recipe needs first in a second root to compare before/after provider swap
    root2 = _fresh_root(tmp_path, "root2")
    _attach_recipe(core, root2, needs)
    rf = root2 / "recipes" / "rcp-routing-demo.json"
    r_before = rf.read_bytes(); doc_before = json.loads(r_before.decode("utf-8"))
    assert "local_ollama_qwen_xl" not in [f.name for f in (root2 / "provider-cards").glob("*.json")]
    _ok(core, "provider-card-save", {"root": str(root2), "card": new_card})
    rp2 = _ok(core, "route-plan", {"root": str(root2), "recipe_path": "recipes/rcp-routing-demo.json"})
    assert rp2["chosen"]["provider_id"] == "local_ollama_qwen_xl"
    assert rf.read_bytes() == r_before
    assert json.loads(rf.read_text(encoding="utf-8"))["provider_needs"] == doc_before["provider_needs"]
    # needs_digest identical, plan differs only by provider/catalog + candidates/chosen
    assert rp2["needs_digest"] == p_before["needs_digest"] == p_after["needs_digest"]
    # changing a provider card's stats (not eligible criteria) does not touch task/recipe either
    q = _card(core, root, "local_ollama_qwen")
    q["stats"]["latency_ms_p50"] = 42
    q.pop("provider_digest", None)  # 有意更新能力卡：去掉旧 provider_digest 让核心重算（保留旧 digest 会被当篡改拒 NF-RTE-014）
    _ok(core, "provider-card-save", {"root": str(root), "card": q})
    assert task_file.read_bytes() == task_before and recipe_file.read_bytes() == recipe_before


# ---------------------------------------------------------------- 12. provider_needs attach task/recipe

def test_12_task_and_recipe_provider_needs_attach(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    needs = _needs("needs_text_local")
    base = _create_base_task(core, root)
    base_file = root / "slot-tasks" / (base + ".json")
    before = base_file.read_bytes()
    # base task has no provider_needs -> route via task fails with NF-RTE-003, no write
    e = _err(core, "route-plan", {"root": str(root), "task_id": base}); assert e["error"]["code"] == "NF-RTE-003"
    assert "provider_needs" in e["error"]["message"]
    # confirm/reason gates zero write
    e = _err(core, "provider-needs-attach", {"root": str(root), "target": "task", "task_id": base, "needs": needs, "reason": "x"})
    assert e["error"]["code"] == "NF-RTE-032" and e["exit"] == 3
    e = _err(core, "provider-needs-attach", {"root": str(root), "target": "task", "task_id": base, "needs": needs, "confirm": True, "reason": "  "})
    assert e["error"]["code"] == "NF-RTE-033" and e["exit"] == 3
    assert base_file.read_bytes() == before
    # invalid needs / bad target zero write
    e = _err(core, "provider-needs-attach", {"root": str(root), "target": "task", "task_id": base, "needs": dict(needs, provider="x"), "confirm": True, "reason": "x"})
    assert e["error"]["code"] == "NF-RTE-003" and base_file.read_bytes() == before
    e = _err(core, "provider-needs-attach", {"root": str(root), "target": "task", "task_id": "st_" + "0" * 16, "needs": needs, "confirm": True, "reason": "x"})
    assert e["error"]["code"] == "NF-RTE-021"
    e = _err(core, "provider-needs-attach", {"root": str(root), "target": "recipe", "recipe_path": "recipes/nope.json", "needs": needs, "confirm": True, "reason": "x"})
    assert e["error"]["code"] == "NF-RTE-022"
    e = _err(core, "provider-needs-attach", {"root": str(root), "target": "recipe", "recipe_path": "../escape.json", "needs": needs, "confirm": True, "reason": "x"})
    assert e["error"]["code"] == "NF-RTE-022"
    # successful task attach -> new version; old file untouched
    r = _attach_task(core, root, base, needs)
    _js("nf-provider-needs-attachment", r)
    assert r["already"] is False and r["changed"] is True and r["target_id"] != base
    assert r["previous_target_id"] == base and r["provider_needs"] == _norm_needs(needs)
    assert r["needs_digest"] == _digest(_norm_needs(needs))
    assert r["receipt_digest"] == _digest({k: v for k, v in r.items() if k != "receipt_digest"})
    assert base_file.read_bytes() == before
    new_file = root / "slot-tasks" / (r["target_id"] + ".json")
    assert new_file.is_file() and new_file.read_bytes() != before
    new_doc = json.loads(new_file.read_text(encoding="utf-8"))
    assert new_doc["provider_needs"] == _norm_needs(needs) and new_doc["task_digest"] == r["target_digest"] and new_doc["id"] == r["target_id"]
    # same needs re-attach -> already=true same id/digest (idempotent)
    r2 = _attach_task(core, root, r["target_id"], needs, at="2026-12-18T04:10:00+08:00")
    assert r2["already"] is True and r2["changed"] is False and r2["target_id"] == r["target_id"] and r2["target_digest"] == r["target_digest"]
    # task route works and reads normalized needs
    pt = _ok(core, "route-plan", {"root": str(root), "task_id": r["target_id"]})
    assert pt["chosen"]["provider_id"] == "local_ollama_qwen"
    # recipe attach writes provider_needs, changes digest, idempotent on repeat
    rf = root / "recipes" / "rcp-routing-demo.json"
    rb = rf.read_bytes()
    rr = _attach_recipe(core, root, needs)
    _js("nf-provider-needs-attachment", rr)
    assert rr["already"] is False and rr["changed"] is True and rr["target_id"] == "rcp-routing-demo"
    assert rr["target_digest"] == _digest(json.loads(rf.read_text(encoding="utf-8")))
    assert rf.read_bytes() != rb and json.loads(rf.read_text(encoding="utf-8"))["provider_needs"] == _norm_needs(needs)
    rr2 = _attach_recipe(core, root, needs, at="2026-12-18T04:11:00+08:00")
    assert rr2["already"] is True and rr2["changed"] is False and rr2["target_digest"] == rr["target_digest"] and rf.read_bytes() == rf.read_bytes()
    pr = _ok(core, "route-plan", {"root": str(root), "recipe_path": "recipes/rcp-routing-demo.json"})
    assert pr["chosen"]["provider_id"] == "local_ollama_qwen"
    # context-assemble still accepts task with provider_needs (V6-48 task_digest recompute consistent)
    refs = json.loads((FIX / "context-manifests" / "refs.json").read_text(encoding="utf-8"))
    m = _ok(core, "context-assemble", {"root": str(root), "call_id": "call_v650_needs", "task_id": r["target_id"], "refs": refs, "token_budget": 150, "at": AT, "by": "v6-50"})
    assert m["task_digest"] == r["target_digest"] and m["tokens_used"] <= 150
    assert _ok(core, "context-verify", {"root": str(root), "call_id": "call_v650_needs"})["ok"] is True


# ---------------------------------------------------------------- 13. tamper / stale / verify

def test_13_tamper_stale_and_verify(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    needs = _needs("needs_text_local")
    saved = _ok(core, "route-save", {"root": str(root), "needs": needs})
    _js("nf-route-plan", saved)
    pid = saved["id"]
    assert pid == "rp_477e66b3a89536b3", pid
    # idempotent save returns identical plan
    assert _ok(core, "route-save", {"root": str(root), "needs": needs}) == saved
    # show/list/verify healthy
    assert _ok(core, "route-show", {"root": str(root), "plan_id": pid}) == saved
    l0 = _ok(core, "route-list", {"root": str(root)})
    _js("nf-route-list", l0)
    assert l0["count"] == 1 and l0["invalid"] == [] and l0["plans"][0]["chosen_provider_id"] == "local_ollama_qwen"
    assert l0["list_digest"] == _digest({"plans": l0["plans"], "invalid": l0["invalid"]})
    v0 = _ok(core, "route-verify", {"root": str(root), "plan_id": pid})
    _js("nf-route-verify", v0)
    assert v0["ok"] is True and v0["stale"] is False and v0["issues"] == []
    assert v0["verify_digest"] == _digest({k: v for k, v in v0.items() if k != "verify_digest"})
    assert v0["plan_digest"] == saved["plan_digest"] == v0["recomputed_plan_digest"]
    # tamper stored plan -> show reject NF-RTE-014; verify ok=false; list invalid; restore ok
    pp = root / "route-plans" / (pid + ".json")
    orig = pp.read_text(encoding="utf-8")
    doc = json.loads(orig); doc["candidates"][1]["why"] = "TAMPERED WHY"
    pp.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    e = _err(core, "route-show", {"root": str(root), "plan_id": pid}); assert e["error"]["code"] == "NF-RTE-014"
    vt = _ok(core, "route-verify", {"root": str(root), "plan_id": pid})
    assert vt["ok"] is False and any(i["code"] == "NF-RTE-014" for i in vt["issues"])
    lt = _ok(core, "route-list", {"root": str(root)})
    assert lt["count"] == 0 and len(lt["invalid"]) == 1 and lt["invalid"][0]["code"] == "NF-RTE-014"
    pp.write_text(orig, encoding="utf-8")
    assert _ok(core, "route-verify", {"root": str(root), "plan_id": pid})["ok"] is True
    # tamper inline plan digest -> NF-RTE-014; recompute digest/id -> NF-RTE-020 recomputed mismatch
    inline = copy.deepcopy(saved); inline["candidates"][0]["why"] = "changed"
    vr = _ok(core, "route-verify", {"root": str(root), "plan": inline})
    assert vr["ok"] is False and any(i["code"] == "NF-RTE-014" and i["path"] == "$.plan_digest" for i in vr["issues"])
    inline2 = copy.deepcopy(inline)
    inline2["plan_digest"] = _digest({k: inline2[k] for k in PLAN_DIGEST_FIELDS})
    inline2["id"] = "rp_" + inline2["plan_digest"][:16]
    vr2 = _ok(core, "route-verify", {"root": str(root), "plan": inline2})
    assert vr2["ok"] is False and any(i["code"] == "NF-RTE-020" for i in vr2["issues"]), vr2["issues"]
    # tamper provider card content -> show rejects, list invalid, plan blocked/chosen null, old plan stale
    cp = root / "provider-cards" / "local_ollama_qwen.json"
    corig = cp.read_text(encoding="utf-8")
    cdoc = json.loads(corig); cdoc["context_limit"] = 999999
    cp.write_text(json.dumps(cdoc, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    e = _err(core, "provider-card-show", {"root": str(root), "provider_id": "local_ollama_qwen"}); assert e["error"]["code"] == "NF-RTE-014"
    lst = _ok(core, "provider-card-list", {"root": str(root)})
    assert lst["count"] == 3 and len(lst["invalid"]) == 1 and lst["invalid"][0]["code"] == "NF-RTE-014" and lst["invalid"][0]["provider_id"] == "local_ollama_qwen"
    val = _ok(core, "provider-card-validate", {"root": str(root), "provider_id": "local_ollama_qwen"})
    assert val["ok"] is False and val["card"] is None and val["issues"][0]["code"] == "NF-RTE-014"
    blocked = _ok(core, "route-plan", {"root": str(root), "needs": needs})
    _js("nf-route-plan", blocked)
    assert blocked["blocked"] is True and blocked["chosen"] is None and blocked["routable"] is False
    assert blocked["candidate_count"] == 3 and len(blocked["invalid_providers"]) == 1
    assert all(c["eligible"] is False or c["chosen"] is False for c in blocked["candidates"]) and all(c["chosen"] is False for c in blocked["candidates"])
    assert "blocked" in blocked["summary"] and "local_ollama_qwen" in blocked["summary"]
    vs = _ok(core, "route-verify", {"root": str(root), "plan_id": pid})
    assert vs["ok"] is False and vs["stale"] is True and any(i["code"] == "NF-RTE-014" and i["path"] == "$.catalog_digest" for i in vs["issues"])
    # route-show still shows intact old plan (digest valid), verify says stale
    assert _ok(core, "route-show", {"root": str(root), "plan_id": pid})["plan_digest"] == saved["plan_digest"]
    # a plan saved while blocked is valid plan with chosen null; route-save refuses overwrite of existing tampered plan file
    cp.write_text(corig, encoding="utf-8")
    assert _ok(core, "route-verify", {"root": str(root), "plan_id": pid})["ok"] is True
    # provider card updated (valid new digest) -> old plan stale; new plan differs; route-save new plan works
    q = _card(core, root, "local_ollama_qwen"); old_dig = q["provider_digest"]; q["context_limit"] = 10000; q.pop("provider_digest", None)
    saved_card = _ok(core, "provider-card-save", {"root": str(root), "card": q})
    assert saved_card["provider_digest"] != old_dig and saved_card["provider_digest"] == _digest({k: v for k, v in saved_card.items() if k != "provider_digest"})
    vs2 = _ok(core, "route-verify", {"root": str(root), "plan_id": pid})
    assert vs2["ok"] is False and vs2["stale"] is True and any(i["code"] == "NF-RTE-014" for i in vs2["issues"])
    p_new = _ok(core, "route-plan", {"root": str(root), "needs": needs})
    assert p_new["plan_digest"] != saved["plan_digest"]
    saved_new = _ok(core, "route-save", {"root": str(root), "needs": needs})
    assert saved_new["id"] != pid and _ok(core, "route-verify", {"root": str(root), "plan_id": saved_new["id"]})["ok"] is True
    # tampered route plan cannot be overwritten by route-save (fail-closed)
    pp2 = root / "route-plans" / (saved_new["id"] + ".json")
    o2 = pp2.read_text(encoding="utf-8"); d2 = json.loads(o2); d2["summary"] = "TAMPER"
    pp2.write_text(json.dumps(d2, ensure_ascii=False), encoding="utf-8")
    e = _err(core, "route-save", {"root": str(root), "needs": needs}); assert e["error"]["code"] == "NF-RTE-014"
    # missing files/fields error matrix
    assert _err(core, "provider-card-show", {"root": str(root), "provider_id": "nope"})["error"]["code"] == "NF-RTE-004"
    assert _err(core, "provider-card-show", {"root": str(root)})["error"]["code"] == "NF-RTE-001"
    assert _err(core, "route-show", {"root": str(root), "plan_id": "rp_" + "0" * 16})["error"]["code"] == "NF-RTE-004"
    assert _err(core, "route-save", {"root": str(root)})["error"]["code"] == "NF-RTE-001"
    bad_card = {"schema": "nf-provider-capability/1", "id": "bad_kind", "name": "bad", "kind": "hybrid", "capabilities": ["text"], "context_limit": 1,
                "cost": {"amount": 0, "unit": "usd_per_1k_tokens"}, "privacy_level": "public", "offline": True}
    e = _err(core, "provider-card-save", {"root": str(root), "card": bad_card}); assert e["error"]["code"] == "NF-RTE-002"
    bad_card2 = dict(bad_card, id="neg_ctx", kind="local", context_limit=-5)
    e = _err(core, "provider-card-save", {"root": str(root), "card": bad_card2}); assert e["error"]["code"] == "NF-RTE-002"
    bad_card3 = dict(bad_card, id="dup_cap", kind="local", context_limit=10, capabilities=["text", "text"])
    e = _err(core, "provider-card-save", {"root": str(root), "card": bad_card3}); assert e["error"]["code"] == "NF-RTE-003"
    wrong = json.loads(corig); wrong["provider_digest"] = "0" * 64
    e = _err(core, "provider-card-save", {"root": str(root), "card": wrong}); assert e["error"]["code"] == "NF-RTE-014"
    # validate inline gives issues (not error) and normalized card on valid
    v = _ok(core, "provider-card-validate", {"card": json.loads(corig)})
    _js("nf-provider-validate", v)
    assert v["ok"] is True and v["source"] == "inline" and v["card"]["provider_digest"] == v["provider_digest"]
    vb = _ok(core, "provider-card-validate", {"card": bad_card})
    assert vb["ok"] is False and vb["card"] is None and vb["issues"] and vb["issues"][0]["code"] == "NF-RTE-002"
    assert vb["validate_digest"] == _digest({k: v for k, v in vb.items() if k != "validate_digest"})


# ---------------------------------------------------------------- 14. CLI parity / consent / Studio / perf / regression

def test_14_cli_parity_consent_studio_static(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path, "root")
    # provider list/show/validate CLI == core
    cli_list = run_cli("--json", "provider", "list", "--root", str(root)).envelope()["result"]
    assert cli_list == _ok(core, "provider-card-list", {"root": str(root)})
    cli_show = run_cli("--json", "provider", "show", "--root", str(root), "--id", "local_ollama_qwen").envelope()["result"]
    assert cli_show == _card(core, root, "local_ollama_qwen")
    card_file = tmp_path / "newcard.json"
    new_card = {"schema": "nf-provider-capability/1", "id": "cli_local_text", "name": "CLI 本地文本", "kind": "local", "capabilities": ["text"],
                "context_limit": 5000, "cost": {"amount": 0, "unit": "usd_per_1k_tokens"}, "privacy_level": "private", "offline": True, "limits": ["CLI 测试卡"]}
    card_file.write_text(json.dumps(new_card, ensure_ascii=False), encoding="utf-8")
    cv = run_cli("--json", "provider", "validate", "--card", str(card_file)).envelope()["result"]
    _js("nf-provider-validate", cv); assert cv["ok"] is True and cv["source"] == "inline"
    r0 = tmp_path / "cli_root"; r0.mkdir()
    saved_cli = run_cli("--json", "provider", "save", "--root", str(r0), "--card", str(card_file)).envelope()["result"]
    assert saved_cli == _ok(core, "provider-card-save", {"root": str(r0), "card": new_card})
    # route plan via request / needs same digest on CLI/core
    req_path = RFIX / "request.json"
    cli_plan = run_cli("--json", "route", "plan", "--root", str(root), "--request", str(req_path)).envelope()["result"]
    core_plan = _ok(core, "route-plan", {"root": str(root), "request": json.loads(req_path.read_text(encoding="utf-8"))})
    assert cli_plan == core_plan and cli_plan["plan_digest"] == core_plan["plan_digest"]
    needs_path = RFIX / "needs_text_local.json"
    cli_plan2 = run_cli("--json", "route", "plan", "--root", str(root), "--needs", str(needs_path)).envelope()["result"]
    assert cli_plan2["plan_digest"] == core_plan["plan_digest"]
    # human output shows local/online + candidates + missing reasons + chosen
    human = run_cli("route", "plan", "--root", str(root), "--needs", str(needs_path))
    assert human.returncode == 0 and "[LOCAL]" in human.stdout and "[ONLINE]" in human.stdout
    assert "MISSING:" in human.stdout and "chosen: local_ollama_qwen" in human.stdout and "candidate_count=4" in human.stdout
    h_imp = run_cli("route", "plan", "--root", str(root), "--needs", str(RFIX / "needs_impossible.json"))
    assert h_imp.returncode == 0 and "chosen: null" in h_imp.stdout and "无合格 provider" in h_imp.stdout and "MISSING:" in h_imp.stdout
    # route save/show/list/verify CLI == core
    cli_saved = run_cli("--json", "route", "save", "--root", str(root), "--needs", str(needs_path)).envelope()["result"]
    core_saved = _ok(core, "route-save", {"root": str(root), "needs": _needs("needs_text_local")})
    assert cli_saved == core_saved
    assert run_cli("--json", "route", "show", "--root", str(root), "--id", cli_saved["id"]).envelope()["result"] == cli_saved
    assert run_cli("--json", "route", "list", "--root", str(root)).envelope()["result"]["list_digest"] == _ok(core, "route-list", {"root": str(root)})["list_digest"]
    cli_ver = run_cli("--json", "route", "verify", "--root", str(root), "--id", cli_saved["id"]).envelope()["result"]
    assert cli_ver == _ok(core, "route-verify", {"root": str(root), "plan_id": cli_saved["id"]}) and cli_ver["ok"] is True
    # CLI attach-needs consent matrix: missing confirm / empty reason -> exit 3; success new task
    base = _create_base_task(core, root)
    env = run_cli("--json", "route", "attach-needs", "--root", str(root), "--target", "task", "--task-id", base, "--needs", str(needs_path), "--reason", "x").envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-RTE-032"
    env = run_cli("--json", "route", "attach-needs", "--root", str(root), "--target", "task", "--task-id", base, "--needs", str(needs_path), "--confirm").envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-RTE-033"
    env = run_cli("--json", "route", "attach-needs", "--root", str(root), "--target", "task", "--task-id", base, "--needs", str(needs_path), "--confirm", "--reason", "cli attach", "--by", "v6-50", "--at", AT2).envelope()
    assert env["ok"] and env["result"]["target_id"] != base and env["result"]["provider_needs"] == _norm_needs(_needs("needs_text_local"))
    assert run_cli("--json", "route", "plan", "--root", str(root), "--task-id", env["result"]["target_id"]).envelope()["result"]["plan_digest"] == cli_plan2["plan_digest"]
    # registry flags prove MCP consent: writes require edit + consent; reads free (runtime in desktop/tests/test_mcp_ops.py::TestProviderCapabilityMcp)
    reg = _ok(core, "capability-registry", {})
    by = {e["name"]: e for e in reg["entries"]}
    assert by["provider-card-save"]["consent_required"] is True and by["provider-card-save"]["capability"] == "edit"
    assert by["route-save"]["consent_required"] is True and by["provider-needs-attach"]["capability"] == "edit"
    assert by["route-plan"]["consent_required"] is False and by["route-plan"]["capability"] is None
    assert by["provider-card-list"]["consent_required"] is False
    # Studio static surface
    win = REPO / "app" / "windows" / "src" / "NFStudio.App"
    svc = (win.parent / "NFStudio.App.Core" / "ProviderService.cs").read_text(encoding="utf-8")
    for op in RT_OPS:
        assert op in svc, op
    xaml = (win / "Pages" / "ProviderPage.xaml").read_text(encoding="utf-8")
    pcs = (win / "Pages" / "ProviderPage.xaml.cs").read_text(encoding="utf-8")
    for token in ["ProviderPage", "ProviderList", "CandidateList", "MissingList", "InvalidList", "ChosenText", "LocalOnlineText", "AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex="]:
        assert token in xaml, token
    for token in ["OnPlan", "OnShow", "OnValidate", "OnSaveCard", "OnVerify", "OnListPlans", "OnAttach", "OnCandidateSelected", "VirtualKey.Escape", "VirtualKey.Enter", "AutomationProperties"]:
        assert token in pcs, token
    mw = (win / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    apps = (win / "AppServices.cs").read_text(encoding="utf-8")
    assert 'x:Name="ProviderNav"' in mw and "OnProvider" in mwcs and "ProviderPage" in mwcs
    assert "ProviderService" in apps and "Providers" in apps


def test_15_performance_route_many_providers(core: Path, tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "perf_root"; (root / "provider-cards").mkdir(parents=True)
    for i in range(200):
        cid = f"perf_provider_{i:03d}"
        card = {"schema": "nf-provider-capability/1", "id": cid, "name": cid, "kind": "local" if i % 2 == 0 else "online",
                "capabilities": ["text", "json_schema"] + (["vision"] if i % 5 == 0 else []),
                "context_limit": 4096 + i * 256, "cost": {"amount": i % 7, "unit": "usd_per_1k_tokens"},
                "privacy_level": ["public", "organization", "private", "local_only"][i % 4], "offline": i % 2 == 0}
        (root / "provider-cards" / f"{cid}.json").write_text(json.dumps(card, ensure_ascii=False), encoding="utf-8")
    needs = {"required_capabilities": ["text", "json_schema"], "min_context_tokens": 8000, "min_privacy_level": "private", "requires_offline": False, "max_cost": 3}
    t0 = time.perf_counter()
    plan = _ok(core, "route-plan", {"root": str(root), "needs": needs})
    dt = time.perf_counter() - t0
    _js("nf-route-plan", plan)
    assert plan["candidate_count"] == 200 and len(plan["candidates"]) == 200
    assert plan["local_count"] == 100 and plan["online_count"] == 100
    assert plan["chosen"] is not None and plan["chosen"]["kind"] in ("local", "online")
    assert plan["eligible_count"] >= 1
    perf_results.append(perf_gate.check_samples("v6_50_e2e.dt.max", budget_ms=5000.0, metric="max", samples_ms=[(dt) * 1000.0], environment=_perf_env))
    t1 = time.perf_counter()
    v = _ok(core, "route-verify", {"root": str(root), "plan": plan})
    dt2 = time.perf_counter() - t1
    assert v['ok'] is True, f'route-verify 200 cards 过慢：{dt2:.2f}s'
    perf_results.append(perf_gate.check_samples("v6_50_e2e.dt2.max", budget_ms=5000.0, metric="max", samples_ms=[(dt2) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


def test_16_regression_existing_v645_v646_v648(core: Path, tmp_path: Path):
    # V6-45: task without provider_needs keeps the exact same digest/id
    root = _fresh_root(tmp_path)
    base = _create_base_task(core, root)
    assert base == BASE_TASK_ID
    # V6-48: context assemble without changes equals V6-48 golden digest; verify ok
    refs = json.loads((FIX / "context-manifests" / "refs.json").read_text(encoding="utf-8"))
    m = _ok(core, "context-assemble", {"root": str(root), "call_id": "call_reg_ctx", "task_id": base, "refs": refs, "token_budget": 150, "at": "2026-12-18T03:40:00+08:00", "by": "v6-49"})
    assert m["context_digest"] == BASE_CTX_DIGEST, m["context_digest"]
    assert m["tokens_used"] <= 150
    assert _ok(core, "context-verify", {"root": str(root), "call_id": "call_reg_ctx"})["ok"] is True
    # V6-45 slot-task-submit still accepts a valid output with no constraint packs; task file unchanged by route ops
    good = {"text": "NF [inputs/brief.md] 依据说明"}
    tf = root / "slot-tasks" / (base + ".json"); tb = tf.read_bytes()
    _ok(core, "route-plan", {"root": str(root), "needs": _needs("needs_text_local")})
    assert tf.read_bytes() == tb
    sub = _ok(core, "slot-task-submit", {"root": str(root), "task_id": base, "output": good})
    assert sub["status"] == "accepted"
    # V6-46 candidate submit/accept still works (no constraint packs): valid candidate accepted & applied
    (root / "target.md").write_text("baseline", encoding="utf-8")
    e = _call(core, "candidate-submit", {"root": str(root), "target": "target.md", "output": good, "task_id": base,
                                         "origin": {"actor": "agent:v650", "context_digest": "0" * 64}, "at": AT, "by": "v6-50"})
    assert e["exit"] == 0, e.get("error")
    item = e["result"]["batch"]["items"][0]
    assert item["validation"]["valid"] is True, item["validation"]["issues"]
    acc = _ok(core, "candidate-accept", {"root": str(root), "candidate_id": item["candidate_id"], "confirm": True, "reason": "regression", "at": AT2})
    assert acc["status"] == "accepted" and (root / "target.md").read_text(encoding="utf-8") == good["text"]
    # V6-49 constraint pack semantics intact alongside provider_needs: attach pack to task with needs -> still works and digest changes only for pack fields
    pack = {"schema": "nf-constraint-pack/1", "id": "cp_v650_reg", "version": "1.0.0", "title": "V6-50 regression pack", "rules": [
        {"id": "brand", "kind": "required_terms", "level": "must", "params": {"terms": ["NF"]}},
    ]}
    _ok(core, "constraint-pack-save", {"root": str(root), "pack": pack})
    att = _attach_task(core, root, base, _needs("needs_text_local"))
    catt = _ok(core, "constraint-attach", {"root": str(root), "target": "task", "task_id": att["target_id"], "pack_id": "cp_v650_reg", "confirm": True, "reason": "regression pack", "at": AT2})
    assert catt["target_id"] != att["target_id"]
    tshow = _ok(core, "slot-task-show", {"root": str(root), "task_id": catt["target_id"]})
    assert tshow["task"]["provider_needs"] == _norm_needs(_needs("needs_text_local")) and tshow["task"]["constraint_packs"][0]["id"] == "cp_v650_reg"
    # context-assemble with both constraint pack + provider_needs works and carries task_digest
    m2 = _ok(core, "context-assemble", {"root": str(root), "call_id": "call_reg_ctx2", "task_id": catt["target_id"], "refs": refs, "token_budget": 400, "at": AT2, "by": "v6-50"})
    assert m2["task_digest"] == catt["target_digest"]
    assert _ok(core, "context-verify", {"root": str(root), "call_id": "call_reg_ctx2"})["ok"] is True
