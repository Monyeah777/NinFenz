"""V7-20 多做法并排对照（nf-recipe-standoff/1）e2e（14 道）。

覆盖 S1–S5：closed schema/夹具/错误码/文档；create 接受同一订单同一 base inputs 的 >=2 个真实备选
（nf-run/1 completed run 或 V7-19 child run + nf-recipe/1），核验摘要生成 comparison 并排表；
逐元数据/recipe/run/步骤字段/输出对齐给等值与 diff（只摆事实 scoring=false/ranking=false，无分数无排名无自动选优）；
每行（含 equal 行）source_refs 可实际回查（file_digest/pointer/value_digest）；缺来源/重复 alt/不同单/不同 base inputs 拒绝零写；
显式 select（confirm + 具名人类 by + reason）记录 selection/history/previous 链，重选同 id 幂等，改选追加且其他备选保留；
tamper→003、stale→004 零写不自动修复；list/show/verify/compare；确定性、引擎 15 轮与 CLI 主流程性能、回归。
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

import perf_gate

from conftest import REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app import debug_session as dbg  # noqa: E402
from nf_app import recipe_standoff as rs  # noqa: E402
from nf_app import run_replay as rr  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-20_RECIPE_STANDOFF_COMPARISON_TOP_BENCHMARK.md"
RS_SCHEMA_DIR = SCHEMA_DIR / "recipe-standoff"
FX = REPO / "app" / "fixtures" / "recipe-standoff"
FX_ROOT = FX / "root"
DRAFT_TWO = json.loads((FX / "drafts" / "draft-two.json").read_text(encoding="utf-8"))
DRAFT_THREE = json.loads((FX / "drafts" / "draft-three.json").read_text(encoding="utf-8"))
ORDER_ID = "po_standoff-demo"
R1 = "runs/po_standoff-demo/r1"
R2 = "runs/po_standoff-demo/r2"
R3 = "runs/po_standoff-demo/r3"
RO = "runs/po_other-demo/r1"
R1_ID = "544d61203d9dd978"
R2_ID = "8e3b4ef17d42c1ea"
R3_ID = "ce6c6eabfbf6c5a2"
RECIPE_A = "rcp-standoff-a@1.0.0"
RECIPE_B = "rcp-standoff-b@1.0.0"
RECIPE_A_REL = "recipes/rcp-standoff-a.1.0.0.json"
RECIPE_B_REL = "recipes/rcp-standoff-b.1.0.0.json"
T0 = "2026-12-19T02:20:00Z"
T1 = "2026-12-19T02:21:00Z"
T2 = "2026-12-19T02:22:00Z"
T3 = "2026-12-19T02:23:00Z"
T4 = "2026-12-19T02:24:00Z"
CHANGE_PARAM = {"kind": "param", "path": "$.steps[0].params.tone", "old": "formal", "new": "concise"}
OLD_SLOT = "第一版：批处理让单位成本下降 32%。"
SLOT_VALUE = json.loads((FX_ROOT / R1 / "inputs.json").read_text(encoding="utf-8"))["SLT-01"]
CHANGE_SLOT = {"kind": "slot", "path": "$.slot_values.SLT-01", "old": SLOT_VALUE, "new": SLOT_VALUE.replace("32%", "48%")}
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
SCHEMA_FILES = ["nf-recipe-standoff.schema.json", "nf-recipe-standoff-verify.schema.json", "nf-recipe-standoff-show.schema.json",
                "nf-recipe-standoff-list.schema.json", "nf-recipe-standoff-compare.schema.json",
                "nf-recipe-standoff-select.schema.json", "nf-recipe-standoff-create.schema.json"]
RSO_CODES = {"NF-RSO-001": 1, "NF-RSO-002": 1, "NF-RSO-003": 3, "NF-RSO-004": 3, "NF-RSO-005": 2, "NF-RSO-006": 1, "NF-RSO-007": 3, "NF-RSO-008": 1}
ALLOWED_ROW_KEYS = {"path", "dimension", "values", "equal", "diff", "source_refs", "status"}
STEP_FIELDS = ["status", "node", "executor", "params", "inputs_digest", "params_digest", "result_digest", "artifact_digest"]


def _cli(root: Path, *args: str, human: bool = False):
    prefix = ("recipe-standoff", "--root", str(root)) if human else ("--json", "recipe-standoff", "--root", str(root))
    return run_cli(*prefix, *args)


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200], res.stdout[:500])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:1200], res.stdout[:500])
    assert env["error"].get("message") and env["error"].get("fix"), env
    assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _js(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _schema(name: str, obj) -> None:
    Draft202012Validator(_read(RS_SCHEMA_DIR / name)).validate(obj)


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(FX_ROOT, root)
    return root


def _state(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            out[rel] = "DIR"
        elif p.is_file():
            out[rel] = _sha(p)
    return out


def _sources(root: Path) -> dict:
    st = _state(root)
    return {k: v for k, v in st.items() if k.startswith("runs/") or k.startswith("recipes/") or k.startswith("replayed-runs/")}


def _store_path(root: Path, sid: str) -> Path:
    return root / "recipe-standoffs" / (sid + ".json")


def _dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj))


def _resign(rec: dict) -> dict:
    out = copy.deepcopy(rec)
    out["standoff_digest"] = digest({k: v for k, v in out.items() if k != "standoff_digest"})
    return out


def _create(root: Path, draft=None, *, by="alice", at=T0) -> dict:
    return _ok(_cli(root, "create", _js(draft if draft is not None else DRAFT_TWO), "--by", by, "--at", at))


def _select(root: Path, sid: str, alt: str, *, confirm: bool = True, reason="explicit pick", by="alice", at=T1) -> dict:
    args = ["select", sid, "--alt", alt, "--at", at]
    if confirm:
        args.append("--confirm")
    if reason is not None:
        args += ["--reason", reason]
    if by is not None:
        args += ["--by", by]
    return _ok(_cli(root, *args))


def _rows(rec: dict) -> dict:
    return {r["path"]: r for r in rec["comparison"]["rows"]}


def _run_bundle(root: Path, rel: str) -> str:
    return rr._bundle_digest(root / rel)[0]


# --------------------------------------------------------------------------- Q01 schema/fixtures/help/codes/docs

def test_q01_schemas_fixtures_help_codes_and_docs(tmp_path):
    assert sorted(p.name for p in RS_SCHEMA_DIR.glob("*.schema.json")) == sorted(SCHEMA_FILES)
    for name in SCHEMA_FILES:
        doc = _read(RS_SCHEMA_DIR / name)
        Draft202012Validator.check_schema(doc)
        assert doc.get("additionalProperties") is False, (name, "需 closed")
        assert doc.get("type") == "object"
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383  # 子目录 schema 不改顶层计数
    rec_schema = _read(RS_SCHEMA_DIR / "nf-recipe-standoff.schema.json")
    assert rec_schema["properties"]["scoring"] == {"const": False}
    assert rec_schema["properties"]["ranking"] == {"const": False}
    assert rec_schema["additionalProperties"] is False

    # error codes 单一真源
    for code, exit_code in RSO_CODES.items():
        assert code in CODES, code
        assert CODES[code]["exit"] == exit_code and CODES[code]["severity"] == "error"
        assert CODES[code]["message"].strip() and CODES[code]["fix"].strip()

    # fixture 是真实 nf-run/1 + nf-assembly-plan/2 + nf-provenance/1 + nf-recipe/1 形态
    run_validator = Draft202012Validator(_read(SCHEMA_DIR / "nf-run-state.schema.json"))
    plan_validator = Draft202012Validator(_read(SCHEMA_DIR / "nf-assembly-plan-v2.schema.json"))
    prov_validator = Draft202012Validator(_read(SCHEMA_DIR / "nf-provenance.schema.json"))
    recipe_validator = Draft202012Validator(_read(SCHEMA_DIR / "nf-recipe.schema.json"))
    expected = {R1: (R1_ID, ORDER_ID, ["S01", "S02"]), R2: (R2_ID, ORDER_ID, ["S01", "S02", "S03"]),
                R3: (R3_ID, ORDER_ID, ["S01", "S02"]), RO: ("182453533b9c6fc4", "po_other-demo", ["S01", "S02"])}
    for rel, (rid, oid, sids) in expected.items():
        d = FX_ROOT / rel
        run = _read(d / "run.json")
        plan = _read(d / "plan.json")
        prov = _read(d / "provenance.json")
        run_validator.validate(run)
        plan_validator.validate(plan)
        prov_validator.validate(prov)
        assert run["run_id"] == rid == run["plan_digest"][:16]
        assert run["status"] == "completed" and run["order_ref"]["order_id"] == oid
        assert run["plan_digest"] == digest(plan)
        assert plan["digest"] == digest({k: v for k, v in plan.items() if k != "digest"})
        assert [s["id"] for s in plan["steps"]] == sids
        assert prov["artifact_digest"] == sha256_hex((d / "result.md").read_bytes())
        for pstep in plan["steps"]:
            art = _read(d / pstep["id"] / "artifact.json")
            assert art == dbg.artifact_for(run["plan_digest"], pstep)
        assert dbg._plan_semantic_issues(plan) == []
    assert _read(FX_ROOT / R1 / "inputs.json") == _read(FX_ROOT / R2 / "inputs.json") == _read(FX_ROOT / R3 / "inputs.json")
    recipes = sorted((FX_ROOT / "recipes").glob("*.json"))
    assert [p.name for p in recipes] == ["rcp-standoff-a.1.0.0.json", "rcp-standoff-b.1.0.0.json"]
    for p in recipes:
        recipe_validator.validate(_read(p))
    from nf_app import recipe_composition as rc
    store = rc._load_recipe_store(FX_ROOT)
    assert store["invalid"] == {} and sorted(store["index"]) == ["rcp-standoff-a", "rcp-standoff-b"]

    # draft fixtures
    assert len(DRAFT_TWO["alternatives"]) == 2 and [a["id"] for a in DRAFT_TWO["alternatives"]] == ["alt_a", "alt_b"]
    assert len(DRAFT_THREE["alternatives"]) == 3 and [a["id"] for a in DRAFT_THREE["alternatives"]] == ["alt_a", "alt_b", "alt_c"]

    # help（不写任何文件）
    before = _state(FX_ROOT)
    res = run_cli("recipe-standoff", "--help")
    assert res.returncode == 0 and "recipe-standoff" in res.stdout
    for sub in ("create", "show", "list", "compare", "select", "verify"):
        assert sub in res.stdout
        r = run_cli("recipe-standoff", sub, "--help")
        assert r.returncode == 0 and sub in r.stdout
    assert _state(FX_ROOT) == before

    # docs §82 与方案 §10
    cli_md = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 82." in cli_md and "recipe-standoff" in cli_md and "nf-recipe-standoff/1" in cli_md
    assert "NF-RSO-003" in cli_md and "NF-RSO-004" in cli_md and "test_v7_20_e2e.py" in cli_md
    plan_doc = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_doc and "nf-recipe-standoff/1" in plan_doc and "test_v7_20_e2e.py" in plan_doc


# --------------------------------------------------------------------------- Q02 create 2 + digest + idempotency

def test_q02_create_two_alternatives_digest_and_idempotent(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)
    sources_before = _sources(root)
    res = _create(root)
    assert res["already"] is False and res["written"] is True and res["changed"] is True
    sid = res["id"]
    assert re.fullmatch(r"rso_[0-9a-f]{16}", sid)
    assert res["path"] == "recipe-standoffs/%s.json" % sid and res["standoff_digest"] == res["standoff"]["standoff_digest"]
    assert res["columns"] == ["alt_a", "alt_b"] and res["alternative_ids"] == ["alt_a", "alt_b"]
    assert res["scoring"] is False and res["ranking"] is False
    _schema("nf-recipe-standoff-create.schema.json", res)

    after = _state(root)
    added = {k: v for k, v in after.items() if k not in before}
    assert set(added) == {"recipe-standoffs", "recipe-standoffs/%s.json" % sid}, added
    assert {k: v for k, v in after.items() if k in before} == before
    assert _sources(root) == sources_before  # 来源 run/recipe 只读，字节不变

    rec = _read(_store_path(root, sid))
    assert canonical_bytes(rec) == canonical_bytes(res["standoff"])
    _schema("nf-recipe-standoff.schema.json", rec)
    assert rec["schema"] == "nf-recipe-standoff/1" and rec["order_id"] == ORDER_ID
    assert rec["base_inputs_digest"] == digest(_read(root / R1 / "inputs.json"))
    assert rec["by"] == {"id": "alice", "kind": "human", "name": "alice"} and rec["at"] == T0
    assert rec["selection"] is None and rec["history"] == []
    assert rec["scoring"] is False and rec["ranking"] is False
    assert rec["standoff_digest"] == digest({k: v for k, v in rec.items() if k != "standoff_digest"})

    a, b = rec["alternatives"]
    assert [a["id"], b["id"]] == ["alt_a", "alt_b"]
    assert a["run"] == {"id": R1_ID, "path": R1, "digest": _run_bundle(root, R1), "schema": "nf-run/1"}
    assert b["run"] == {"id": R2_ID, "path": R2, "digest": _run_bundle(root, R2), "schema": "nf-run/1"}
    assert a["recipe"] == {"id": "rcp-standoff-a", "version": "1.0.0", "path": RECIPE_A_REL, "digest": digest(_read(root / RECIPE_A_REL))}
    assert b["recipe"]["id"] == "rcp-standoff-b" and b["recipe"]["digest"] == digest(_read(root / RECIPE_B_REL))
    assert [s["id"] for s in a["steps"]] == ["S01", "S02"] and [s["id"] for s in b["steps"]] == ["S01", "S02", "S03"]
    for alt, rel in ((a, R1), (b, R2)):
        run = _read(root / rel / "run.json")
        plan = _read(root / rel / "plan.json")
        out = digest({"result": sha256_hex((root / rel / "result.md").read_bytes()),
                      "steps": {s["id"]: s["artifact_digest"] for s in alt["steps"]}})
        assert alt["outputs_digest"] == out
        assert alt["inputs_digest"] == digest(_read(root / rel / "inputs.json"))
        assert alt["result_digest"] == sha256_hex((root / rel / "result.md").read_bytes())
        for st, pstep in zip(alt["steps"], plan["steps"]):
            art = _read(root / rel / st["artifact"])
            assert st["result_digest"] == art["result_digest"] and st["params_digest"] == art["params_digest"]
            assert st["inputs_digest"] == art["inputs_digest"]
            assert st["artifact_digest"] == digest(art) == run["steps"][["S01", "S02", "S03"].index(st["id"])]["artifact_digest"]
            assert st["params"] == pstep["params"] and st["node"] == pstep["node"] and st["executor"] == pstep["executor"]
    # comparison counts
    c = rec["comparison"]
    assert c["row_count"] == len(c["rows"]) == c["equal_count"] + c["different_count"] + c["unresolved_count"]
    assert c["unresolved_count"] == 0 and c["equal_count"] > 0 and c["different_count"] > 0

    # 重复 create 幂等：同一 id、字节不变（即使 --at/--by 不同）
    path = _store_path(root, sid)
    sha_before = _sha(path)
    res2 = _ok(_cli(root, "create", _js(DRAFT_TWO), "--by", "bob", "--at", T2))
    assert res2["already"] is True and res2["written"] is False and res2["changed"] is False
    assert res2["id"] == sid and res2["standoff_digest"] == res["standoff_digest"]
    assert _sha(path) == sha_before and res2["standoff"]["by"]["id"] == "alice" and res2["standoff"]["at"] == T0
    assert rs.verify_standoff(root, sid)["verified"] is True


# --------------------------------------------------------------------------- Q03 create 3 + stable order + compare

def test_q03_create_three_alternatives_stable_order_and_compare(tmp_path):
    root = _fresh(tmp_path)
    res = _create(root, DRAFT_THREE, at=T0)
    sid = res["id"]
    rec = res["standoff"]
    _schema("nf-recipe-standoff.schema.json", rec)
    assert [a["id"] for a in rec["alternatives"]] == ["alt_a", "alt_b", "alt_c"]
    assert rec["comparison"]["columns"] == ["alt_a", "alt_b", "alt_c"]
    assert res["columns"] == ["alt_a", "alt_b", "alt_c"] and res["alternative_count"] == 3
    assert [a["run"]["path"] for a in rec["alternatives"]] == [R1, R2, R3]
    assert rec["alternatives"][2]["recipe"]["id"] == "rcp-standoff-a"
    rows = _rows(rec)
    for row in rec["comparison"]["rows"]:
        assert list(row["values"].keys()) == ["alt_a", "alt_b", "alt_c"] or set(row["values"]) == {"alt_a", "alt_b", "alt_c"}
        assert set(row) <= ALLOWED_ROW_KEYS
    # 三备选时：等值/差异按全部 columns 计算
    assert rows["$.steps.S02.node"]["equal"] is True and rows["$.steps.S02.node"]["values"] == {"alt_a": "N03", "alt_b": "N03", "alt_c": "N03"}
    assert rows["$.recipe.version"]["equal"] is True
    assert rows["$.recipe.id"]["equal"] is False and rows["$.recipe.id"]["values"]["alt_c"] == "rcp-standoff-a"
    assert rows["$.recipe.id"]["diff"] == {"kind": "value", "changed_alts": ["alt_b"]}
    s03 = rows["$.steps.S03.status"]
    assert s03["equal"] is False and s03["diff"] == {"kind": "missing", "present_alts": ["alt_b"], "missing_alts": ["alt_a", "alt_c"]}
    assert s03["values"] == {"alt_a": None, "alt_b": "done", "alt_c": None}
    # 文本 diff 对每一对不相等的备选给 pair
    txt = rows["$.outputs.result"]
    assert txt["diff"]["kind"] == "text" and len(txt["diff"]["pairs"]) == 3  # a-b / a-c / b-c 两两不相等的都列
    assert {(p["left"], p["right"]) for p in txt["diff"]["pairs"]} == {("alt_a", "alt_b"), ("alt_a", "alt_c"), ("alt_b", "alt_c")}
    assert all(p["blocks"] for p in txt["diff"]["pairs"])

    before = _state(root)
    comp = _ok(_cli(root, "compare", sid))
    _schema("nf-recipe-standoff-compare.schema.json", comp)
    assert comp["columns"] == rec["comparison"]["columns"] and comp["rows"] == rec["comparison"]["rows"]
    assert comp["row_count"] == rec["comparison"]["row_count"] == 35
    assert comp["equal_count"] == rec["comparison"]["equal_count"]
    assert comp["different_count"] == rec["comparison"]["different_count"] and comp["unresolved_count"] == 0
    assert comp["scoring"] is False and comp["ranking"] is False
    assert comp["selection"] is None and comp["selection_status"] == "unselected" and comp["selected_alt_id"] is None
    assert comp["comparison_digest"] == digest({k: v for k, v in comp.items() if k != "comparison_digest"})
    assert _state(root) == before  # compare 只读零写

    # 顺序稳定：同一 draft 再次 create 同 id；反序 draft 按给定顺序并产生不同 id
    again = _create(root, DRAFT_THREE, at=T2)
    assert again["already"] is True and again["id"] == sid
    rev = {"order_id": ORDER_ID, "alternatives": list(reversed(DRAFT_THREE["alternatives"]))}
    res_rev = _create(root, rev, at=T0)
    assert res_rev["id"] != sid and res_rev["columns"] == ["alt_c", "alt_b", "alt_a"]
    assert res_rev["row_count"] == 35 and res_rev["equal_count"] == rec["comparison"]["equal_count"]
    # 同一进程内模型重复也确定
    m = rs.compare_standoff(root, sid)
    assert m["comparison_digest"] == comp["comparison_digest"]


# --------------------------------------------------------------------------- Q04 V7-19 child run alternative

def _replay(root: Path, change: dict, *, at=T0) -> dict:
    res = run_cli("--json", "run-replay", "--root", str(root), "replay", "--run", R1_ID,
                  "--change", _js(change), "--by", "tester", "--at", at)
    return _ok(res)


def test_q04_v719_child_run_as_alternative(tmp_path):
    root = _fresh(tmp_path)
    rep = _replay(root, CHANGE_PARAM)
    child = rep["replay"]["child"]
    child_id, child_path = child["run_id"], child["path"]
    assert child_path == "replayed-runs/" + child_id and child_path not in _state(FX_ROOT)
    child_run = _read(root / child_path / "run.json")
    assert child_run["schema"] == "nf-run-replay-child/1" and child_run["status"] == "completed"
    draft = {"order_id": ORDER_ID, "alternatives": [
        {"id": "alt_a", "label": "做法 A：批处理", "run": R1, "recipe": RECIPE_A},
        {"id": "alt_b", "label": "做法 A 重放：tone concise", "run": child_path, "recipe": RECIPE_A},
    ]}
    res = _create(root, draft, at=T0)
    rec = res["standoff"]
    _schema("nf-recipe-standoff.schema.json", rec)
    b = rec["alternatives"][1]
    assert b["run"]["schema"] == "nf-run-replay-child/1" and b["run"]["id"] == child_id
    assert b["run"]["digest"] == _run_bundle(root, child_path)
    assert [s["id"] for s in b["steps"]] == ["S01", "S02"]
    rows = _rows(rec)
    # param change 不改 inputs / result.md → base inputs 等值、result 文本等值；S01 params 差异可回源
    assert rows["$.base_inputs_digest"]["equal"] is True
    assert rows["$.outputs.result"]["equal"] is True and rows["$.outputs.result_digest"]["equal"] is True
    assert rows["$.outputs_digest"]["equal"] is False
    s01 = rows["$.steps.S01.params"]
    assert s01["equal"] is False and s01["values"]["alt_a"] == {"style": "plain", "tone": "formal"}
    assert s01["values"]["alt_b"] == {"style": "plain", "tone": "concise"}
    assert rows["$.steps.S02.params"]["equal"] is True
    assert rows["$.steps.S01.result_digest"]["equal"] is False and rows["$.steps.S02.result_digest"]["equal"] is False
    for ref in s01["source_refs"]:
        assert ref["run_id"] == (R1_ID if ref["alt"] == "alt_a" else child_id)
        rs.resolve_source_ref(root, ref)
    v = rs.verify_standoff(root, res["id"])
    assert v["verified"] is True and all(v["checks"].values())
    # child run 源被改 → stale 004（零写）
    child_result = root / child_path / "result.md"
    orig = child_result.read_bytes()
    child_result.write_bytes(orig + b"\nTAMPER\n")
    store_sha = _sha(_store_path(root, res["id"]))
    _err(_cli(root, "verify", res["id"]), "NF-RSO-004")
    _err(_cli(root, "compare", res["id"]), "NF-RSO-004")
    assert _sha(_store_path(root, res["id"])) == store_sha
    child_result.write_bytes(orig)
    assert _ok(_cli(root, "verify", res["id"]))["verified"] is True
    # slot change child 的 inputs 已变 → base inputs 不同 → 002 拒绝
    rep_slot = _replay(root, CHANGE_SLOT, at=T1)
    child_slot = rep_slot["replay"]["child"]["path"]
    draft_bad = {"order_id": ORDER_ID, "alternatives": [
        {"id": "alt_a", "label": "A", "run": R1, "recipe": RECIPE_A},
        {"id": "alt_b", "label": "A slot change", "run": child_slot, "recipe": RECIPE_A},
    ]}
    _err(_cli(root, "create", _js(draft_bad), "--by", "alice", "--at", T0), "NF-RSO-002")


# --------------------------------------------------------------------------- Q05 facts only / no score / no auto select

def test_q05_facts_only_no_scoring_ranking_or_auto_select(tmp_path):
    root = _fresh(tmp_path)
    res = _create(root)
    sid = res["id"]
    rec = res["standoff"]
    comp = _ok(_cli(root, "compare", sid))
    assert rec["scoring"] is False and rec["ranking"] is False
    assert comp["scoring"] is False and comp["ranking"] is False
    assert rec["selection"] is None and rec["history"] == [] and comp["selection"] is None
    assert comp["selection_status"] == "unselected" and comp["selected_alt_id"] is None

    forbidden = re.compile(r"^(score|scores|scoring_value|rank|ranked|best|best_alt|winner|grade|rating|points|total_score|order_by_score)$", re.I)

    def walk(obj, path="$"):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in ("scoring", "ranking") and path == "$":
                    continue
                assert not forbidden.match(str(k)), (path, k)
                walk(v, path + "." + str(k))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, path + "[%d]" % i)

    walk(rec)
    walk({k: v for k, v in comp.items() if k not in ("scoring", "ranking")})
    for row in rec["comparison"]["rows"]:
        assert set(row) <= ALLOWED_ROW_KEYS
        assert "score" not in _js(row).lower() and "rank" not in _js(row).lower()
    # schema 强制 scoring/ranking 只能是 false
    v = Draft202012Validator(_read(RS_SCHEMA_DIR / "nf-recipe-standoff.schema.json"))
    for field in ("scoring", "ranking"):
        bad = copy.deepcopy(rec)
        bad[field] = True
        assert not v.is_valid(bad), field
        bad[field] = None
        assert not v.is_valid(bad), field
        bad[field] = 0
        assert not v.is_valid(bad), field
    # 即使重签 standoff_digest 也拒（verify）
    path = _store_path(root, sid)
    clean = path.read_bytes()
    for field in ("scoring", "ranking"):
        bad = _resign({**copy.deepcopy(rec), field: True})
        _dump(path, bad)
        _err(_cli(root, "verify", sid), "NF-RSO-003")
        _err(_cli(root, "compare", sid), "NF-RSO-003")
    path.write_bytes(clean)
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # create/compare/verify/show 都不会自动产生 selection
    _ok(_cli(root, "show", sid))
    _ok(_cli(root, "list"))
    assert _read(path)["selection"] is None and _read(path)["history"] == []
    assert _ok(_cli(root, "list"))["records"][0]["selection_status"] == "unselected"


# --------------------------------------------------------------------------- Q06 rows alignment / diff / equal / missing

def test_q06_rows_equal_diff_missing_and_alignment(tmp_path):
    root = _fresh(tmp_path)
    rec = _create(root)["standoff"]
    rows = rec["comparison"]["rows"]
    byp = {r["path"]: r for r in rows}
    assert rec["comparison"]["columns"] == ["alt_a", "alt_b"]
    expected_paths = ["$.order_id", "$.base_inputs_digest", "$.recipe.id", "$.recipe.version", "$.recipe.digest",
                      "$.run.id", "$.run.schema", "$.run.digest"]
    for sid in ("S01", "S02", "S03"):
        expected_paths += ["$.steps.%s.%s" % (sid, f) for f in STEP_FIELDS]
    expected_paths += ["$.outputs.result", "$.outputs.result_digest", "$.outputs_digest"]
    assert [r["path"] for r in rows] == expected_paths  # 行顺序稳定确定
    assert len(rows) == 35
    dims = {"$.order_id": "meta", "$.base_inputs_digest": "meta", "$.recipe.id": "recipe", "$.run.id": "run"}
    for p, d in dims.items():
        assert byp[p]["dimension"] == d
    assert all(byp["$.steps.%s.%s" % (sid, f)]["dimension"] == "step" for sid in ("S01", "S02", "S03") for f in STEP_FIELDS)
    assert byp["$.outputs.result"]["dimension"] == "output"

    assert byp["$.order_id"]["equal"] is True and byp["$.order_id"]["values"] == {"alt_a": ORDER_ID, "alt_b": ORDER_ID}
    assert byp["$.base_inputs_digest"]["equal"] is True
    assert byp["$.order_id"].get("diff") is None and len(byp["$.order_id"]["source_refs"]) == 2
    assert byp["$.recipe.version"]["equal"] is True and byp["$.run.schema"]["equal"] is True
    rid = byp["$.recipe.id"]
    assert rid["equal"] is False and rid["diff"] == {"kind": "value", "changed_alts": ["alt_b"]}
    assert rid["values"] == {"alt_a": "rcp-standoff-a", "alt_b": "rcp-standoff-b"}
    assert byp["$.recipe.digest"]["equal"] is False and byp["$.run.id"]["equal"] is False and byp["$.run.digest"]["equal"] is False

    s01p = byp["$.steps.S01.params"]
    assert s01p["equal"] is False and s01p["diff"] == {"kind": "value", "changed_alts": ["alt_b"]}
    assert s01p["values"] == {"alt_a": {"style": "plain", "tone": "formal"}, "alt_b": {"style": "plain", "tone": "concise"}}
    assert byp["$.steps.S01.node"]["equal"] is True and byp["$.steps.S01.status"]["equal"] is True
    assert byp["$.steps.S01.executor"]["equal"] is True
    assert byp["$.steps.S01.inputs_digest"]["equal"] is True
    assert byp["$.steps.S01.params_digest"]["equal"] is False and byp["$.steps.S01.result_digest"]["equal"] is False
    assert byp["$.steps.S01.artifact_digest"]["equal"] is False
    assert byp["$.steps.S02.params"]["equal"] is False
    assert byp["$.steps.S02.params"]["values"]["alt_b"] == {"style": "note", "detail": "high"}
    assert byp["$.steps.S02.node"]["equal"] is True and byp["$.steps.S02.inputs_digest"]["equal"] is True
    assert byp["$.steps.S02.params_digest"]["equal"] is False

    for f in STEP_FIELDS:
        row = byp["$.steps.S03.%s" % f]
        assert row["equal"] is False, f
        assert row["diff"] == {"kind": "missing", "present_alts": ["alt_b"], "missing_alts": ["alt_a"]}, f
        assert row["values"]["alt_a"] is None and row["values"]["alt_b"] is not None, f
        assert row["status"] == "resolved" and len(row["source_refs"]) == 2, f

    txt = byp["$.outputs.result"]
    assert txt["equal"] is False and txt["diff"]["kind"] == "text"
    assert len(txt["diff"]["pairs"]) == 1
    pair = txt["diff"]["pairs"][0]
    assert pair["left"] == "alt_a" and pair["right"] == "alt_b" and len(pair["blocks"]) >= 1
    old_all = "".join(x for b in pair["blocks"] for x in b["old_lines"])
    new_all = "".join(x for b in pair["blocks"] for x in b["new_lines"])
    assert "做法 A" in old_all and "做法 B" in new_all and old_all != new_all
    assert all(b["op"] in ("replace", "delete", "insert") for b in pair["blocks"])
    assert byp["$.outputs.result_digest"]["equal"] is False and byp["$.outputs_digest"]["equal"] is False
    assert byp["$.outputs.result"]["values"]["alt_a"] == (root / R1 / "result.md").read_text(encoding="utf-8")

    # 全部 35 行：values 覆盖全部 columns；equal<>diff 一致；任何行都有 source_refs
    for row in rows:
        assert set(row["values"]) == {"alt_a", "alt_b"}
        assert row["status"] == "resolved" and len(row["source_refs"]) >= 2
        vals = row["values"]
        eq = vals["alt_a"] is not None and vals["alt_b"] is not None and canonical_bytes(vals["alt_a"]) == canonical_bytes(vals["alt_b"])
        assert row["equal"] is eq, row["path"]
        assert ("diff" in row) is (not row["equal"]), row["path"]
        if row["equal"]:
            assert "diff" not in row
    assert rec["comparison"]["equal_count"] == sum(1 for r in rows if r["equal"])
    assert rec["comparison"]["different_count"] == sum(1 for r in rows if not r["equal"])
    assert rec["comparison"]["unresolved_count"] == 0


# --------------------------------------------------------------------------- Q07 source refs resolve

def test_q07_every_row_and_diff_source_refs_resolve_to_actual_data(tmp_path):
    root = _fresh(tmp_path)
    res = _create(root)
    rec = res["standoff"]
    sid = res["id"]
    columns = rec["comparison"]["columns"]
    alt_by_id = {a["id"]: a for a in rec["alternatives"]}
    refs_checked = 0
    for row in rec["comparison"]["rows"]:
        assert row["source_refs"], (row["path"], "每行(含 equal)都必须有证据")
        alt_seen = {r["alt"] for r in row["source_refs"]}
        for ref in row["source_refs"]:
            assert ref["alt"] in columns and ref["alt"] in alt_seen
            assert ref["run_id"] == alt_by_id[ref["alt"]]["run"]["id"]
            assert ref["path"].startswith(("runs/", "replayed-runs/", "recipes/"))
            target = root / ref["path"]
            assert target.is_file() and _sha(target) == ref["file_digest"]
            value = rs.resolve_source_ref(root, ref)
            if ref["pointer"] == "$":
                assert sha256_hex(value.encode("utf-8")) == ref["value_digest"]
            else:
                assert digest(value) == ref["value_digest"]
            if row["dimension"] == "step":
                step_id = row["path"].split(".")[2]
                assert ref["step"] == step_id
                assert ref["path"] in (R1 + "/" + step_id + "/artifact.json", R1 + "/plan.json", R1 + "/run.json",
                                       R2 + "/" + step_id + "/artifact.json", R2 + "/plan.json", R2 + "/run.json")
            else:
                assert ref["step"] is None
            refs_checked += 1
    assert refs_checked >= 70

    rows = _rows(rec)

    def ref_for(path, alt):
        rs_ = [r for r in rows[path]["source_refs"] if r["alt"] == alt]
        assert len(rs_) == 1, (path, alt, rs_)
        return rs_[0]

    # 直接值可回源：resolve(ref) == row value
    for path in ("$.order_id", "$.steps.S01.params", "$.steps.S01.node", "$.steps.S01.executor", "$.steps.S01.status",
                 "$.steps.S01.inputs_digest", "$.steps.S01.params_digest", "$.steps.S01.result_digest",
                 "$.steps.S01.artifact_digest", "$.steps.S02.params", "$.recipe.id", "$.recipe.version"):
        for alt in ("alt_a", "alt_b"):
            val = rs.resolve_source_ref(root, ref_for(path, alt))
            assert val == rows[path]["values"][alt], (path, alt)
    # 整文档 digest 可回源
    assert digest(rs.resolve_source_ref(root, ref_for("$.base_inputs_digest", "alt_a"))) == rows["$.base_inputs_digest"]["values"]["alt_a"]
    assert digest(rs.resolve_source_ref(root, ref_for("$.recipe.digest", "alt_b"))) == rows["$.recipe.digest"]["values"]["alt_b"]
    # 文本与文本 digest
    for alt, rel in (("alt_a", R1), ("alt_b", R2)):
        text = rs.resolve_source_ref(root, ref_for("$.outputs.result", alt))
        assert text == rows["$.outputs.result"]["values"][alt] == (root / rel / "result.md").read_text(encoding="utf-8")
        assert sha256_hex(text.encode("utf-8")) == rows["$.outputs.result_digest"]["values"][alt]
    # missing 行的缺失侧证据指向 run.json（证明该 run 的步骤清单里没有该 step），present 侧指向真实 artifact
    s03 = rows["$.steps.S03.params"]
    for ref in s03["source_refs"]:
        if ref["alt"] == "alt_a":
            assert ref["path"] == R1 + "/run.json" and ref["pointer"] == ""
            assert "S03" not in [s["id"] for s in _read(root / R1 / "run.json")["steps"]]
        else:
            assert ref["path"] == R2 + "/S03/artifact.json" or ref["path"] == R2 + "/plan.json"
    # 坏/缺来源不会伪装：坏 pointer、缺文件、错 value_digest
    good = ref_for("$.steps.S01.params", "alt_a")
    bad_ptr = dict(good, pointer="/nope")
    with pytest.raises(AppError) as ei:
        rs.resolve_source_ref(root, bad_ptr)
    assert ei.value.code == "NF-RSO-003"
    missing = dict(good, path="runs/nope/run.json")
    with pytest.raises(AppError) as ei:
        rs.resolve_source_ref(root, missing)
    assert ei.value.code == "NF-RSO-004"
    bad_vd = dict(good, value_digest="0" * 64)
    with pytest.raises(AppError) as ei:
        rs.resolve_source_ref(root, bad_vd)
    assert ei.value.code == "NF-RSO-003"
    # _make_ref 对无法解析的来源返回 None（不伪造 ref），调用方标 unresolved
    fake_info = {"id": "alt_a", "shas": {"runs/nope.json": "a" * 64}, "run_doc": {"run_id": "x"}}
    assert rs._make_ref(root, fake_info, "runs/nope.json", "", {}) is None
    # 篡改 ref 后重签 → verify 003
    path = _store_path(root, sid)
    clean = path.read_bytes()
    bad = copy.deepcopy(rec)
    row = next(r for r in bad["comparison"]["rows"] if r["path"] == "$.steps.S01.params")
    row["source_refs"][0]["value_digest"] = "0" * 64
    _dump(path, _resign(bad))
    _err(_cli(root, "verify", sid), "NF-RSO-003")
    bad = copy.deepcopy(rec)
    row = next(r for r in bad["comparison"]["rows"] if r["path"] == "$.steps.S01.params")
    row["source_refs"][0]["pointer"] = "/nope"
    _dump(path, _resign(bad))
    _err(_cli(root, "verify", sid), "NF-RSO-003")
    path.write_bytes(clean)
    assert _ok(_cli(root, "verify", sid))["verified"] is True


# --------------------------------------------------------------------------- Q08 reject invalid drafts

def test_q08_invalid_drafts_rejected_zero_write(tmp_path):
    root = _fresh(tmp_path)
    before = _state(root)

    def bad(draft, code, *extra, by="alice", at=T0):
        args = ["create"]
        if draft is not None:
            args.append(draft if isinstance(draft, str) else _js(draft))
        if by is not None:
            args += ["--by", by]
        if at is not None:
            args += ["--at", at]
        args += list(extra)
        return _err(_cli(root, *args), code)

    bad([DRAFT_TWO], "NF-RSO-001")
    bad({**DRAFT_TWO, "extra": 1}, "NF-RSO-001")
    bad({"order_id": 5, "alternatives": DRAFT_TWO["alternatives"]}, "NF-RSO-001")
    bad({"order_id": ORDER_ID, "alternatives": DRAFT_TWO["alternatives"][:1]}, "NF-RSO-002")
    bad({"order_id": ORDER_ID, "alternatives": "nope"}, "NF-RSO-002")
    bad({"order_id": ORDER_ID}, "NF-RSO-002")
    bad({"order_id": ORDER_ID, "alternatives": []}, "NF-RSO-002")
    dup_id = {"order_id": ORDER_ID, "alternatives": [DRAFT_TWO["alternatives"][0], dict(DRAFT_TWO["alternatives"][1], id="alt_a")]}
    bad(dup_id, "NF-RSO-002")
    same_run = {"order_id": ORDER_ID, "alternatives": [DRAFT_TWO["alternatives"][0], dict(DRAFT_TWO["alternatives"][1], run=R1, recipe=RECIPE_A)]}
    bad(same_run, "NF-RSO-002")
    bad({"order_id": ORDER_ID, "alternatives": [dict(DRAFT_TWO["alternatives"][0], id="Alt A"), DRAFT_TWO["alternatives"][1]]}, "NF-RSO-001")
    bad({"order_id": ORDER_ID, "alternatives": [dict(DRAFT_TWO["alternatives"][0], label="  "), DRAFT_TWO["alternatives"][1]]}, "NF-RSO-001")
    bad({"order_id": ORDER_ID, "alternatives": [dict(DRAFT_TWO["alternatives"][0], extra=1), DRAFT_TWO["alternatives"][1]]}, "NF-RSO-001")
    no_run = {"order_id": ORDER_ID, "alternatives": [{k: v for k, v in DRAFT_TWO["alternatives"][0].items() if k != "run"}, DRAFT_TWO["alternatives"][1]]}
    bad(no_run, "NF-RSO-002")
    no_recipe = {"order_id": ORDER_ID, "alternatives": [{k: v for k, v in DRAFT_TWO["alternatives"][0].items() if k != "recipe"}, DRAFT_TWO["alternatives"][1]]}
    bad(no_recipe, "NF-RSO-002")
    # 缺来源 / 越界 / 不同单
    bad({"order_id": ORDER_ID, "alternatives": [dict(DRAFT_TWO["alternatives"][0], run="runs/po_standoff-demo/nope"), DRAFT_TWO["alternatives"][1]]}, "NF-RSO-005")
    bad({"order_id": ORDER_ID, "alternatives": [dict(DRAFT_TWO["alternatives"][0], run="runs/../../etc/passwd"), DRAFT_TWO["alternatives"][1]]}, "NF-RSO-008")
    bad({"order_id": ORDER_ID, "alternatives": [dict(DRAFT_TWO["alternatives"][0], run=str(root / R1)), DRAFT_TWO["alternatives"][1]]}, "NF-RSO-008")
    bad({"order_id": ORDER_ID, "alternatives": [dict(DRAFT_TWO["alternatives"][0], run=RECIPE_A_REL), DRAFT_TWO["alternatives"][1]]}, "NF-RSO-008")
    bad({"order_id": ORDER_ID, "alternatives": [dict(DRAFT_TWO["alternatives"][0], run="deadbeefdeadbeef"), DRAFT_TWO["alternatives"][1]]}, "NF-RSO-005")
    bad({"order_id": ORDER_ID, "alternatives": [DRAFT_TWO["alternatives"][0], dict(DRAFT_TWO["alternatives"][1], recipe="rcp-nope@1.0.0")]}, "NF-RSO-005")
    bad({"order_id": ORDER_ID, "alternatives": [DRAFT_TWO["alternatives"][0], dict(DRAFT_TWO["alternatives"][1], recipe="../../x.json")]}, "NF-RSO-008")
    bad({"order_id": ORDER_ID, "alternatives": [DRAFT_TWO["alternatives"][0], dict(DRAFT_TWO["alternatives"][1], run=RO, recipe=RECIPE_B)]}, "NF-RSO-002")
    bad({**DRAFT_TWO, "order_id": "po_wrong"}, "NF-RSO-002")
    # 人工门禁与坏 JSON/坏 at
    bad(DRAFT_TWO, "NF-RSO-006", by=None)
    bad(DRAFT_TWO, "NF-RSO-006", by="gpt-4")
    bad(DRAFT_TWO, "NF-RSO-006", by="ai")
    bad(DRAFT_TWO, "NF-RSO-006", "--by-json", _js({"id": "x", "kind": "machine", "name": "X"}), by=None)
    bad(DRAFT_TWO, "NF-RSO-006", "--by-json", _js({"id": "auto-bot", "kind": "human", "name": "Bot"}), by=None)
    bad(_js(DRAFT_TWO), "NF-RSO-001", at="x" * 80)
    bad("{not json", "NF-RSO-001")
    bad("no-such-draft-file.json", "NF-RSO-001")
    assert _state(root) == before and not (root / "recipe-standoffs").exists()

    # 损坏 recipe 文件（存在但非 nf-recipe/1）→ 002 零写
    (root / "recipes" / "broken.json").write_bytes(canonical_bytes({"schema": "nf-recipe/1", "id": "x"}))
    mid = _state(root)
    _err(_cli(root, "create", _js({"order_id": ORDER_ID, "alternatives": [DRAFT_TWO["alternatives"][0],
         dict(DRAFT_TWO["alternatives"][1], recipe="recipes/broken.json")]}), "--by", "alice", "--at", T0), "NF-RSO-002")
    assert _state(root) == mid and not (root / "recipe-standoffs").exists()

    # 不同 base inputs（同单同 plan，改 inputs 值）→ 002 零写
    alt_inputs_dir = root / "runs" / "po_standoff-demo" / "r1x"
    shutil.copytree(root / R1, alt_inputs_dir)
    inp = _read(alt_inputs_dir / "inputs.json")
    inp["SLT-01"] = "被替换的输入\n"
    (alt_inputs_dir / "inputs.json").write_bytes(canonical_bytes(inp))
    mid2 = _state(root)
    _err(_cli(root, "create", _js({"order_id": ORDER_ID, "alternatives": [DRAFT_TWO["alternatives"][0],
         dict(DRAFT_TWO["alternatives"][1], run="runs/po_standoff-demo/r1x", recipe=RECIPE_A)]}), "--by", "alice", "--at", T0), "NF-RSO-002")
    assert _state(root) == mid2 and not (root / "recipe-standoffs").exists()

    # 来源 run 内部被改坏（artifact 与 artifact_for 不符）→ 003 零写
    tam_dir = root / "runs" / "po_standoff-demo" / "r1t"
    shutil.copytree(root / R1, tam_dir)
    art = _read(tam_dir / "S01" / "artifact.json")
    art["result_digest"] = "0" * 64
    (tam_dir / "S01" / "artifact.json").write_bytes(canonical_bytes(art))
    mid3 = _state(root)
    _err(_cli(root, "create", _js({"order_id": ORDER_ID, "alternatives": [DRAFT_TWO["alternatives"][0],
         dict(DRAFT_TWO["alternatives"][1], run="runs/po_standoff-demo/r1t", recipe=RECIPE_A)]}), "--by", "alice", "--at", T0), "NF-RSO-003")
    assert _state(root) == mid3 and not (root / "recipe-standoffs").exists()


# --------------------------------------------------------------------------- Q09 select gate matrix

def test_q09_select_requires_confirm_reason_named_human_and_existing_alt(tmp_path):
    root = _fresh(tmp_path)
    res = _create(root)
    sid = res["id"]
    path = _store_path(root, sid)
    sha0 = _sha(path)
    state0 = _state(root)

    def bad(args, code):
        env = _err(_cli(root, *args), code)
        assert _sha(path) == sha0 and _state(root) == state0, (args, "零写")
        return env

    g = ["select", sid, "--alt", "alt_a", "--by", "alice", "--reason", "A 更清晰", "--at", T1]
    bad(g, "NF-RSO-006")  # 缺 --confirm
    bad(["select", sid, "--alt", "alt_a", "--confirm", "--by", "alice", "--at", T1], "NF-RSO-006")  # 缺 reason
    bad(["select", sid, "--alt", "alt_a", "--confirm", "--by", "alice", "--reason", "   ", "--at", T1], "NF-RSO-006")  # 空 reason
    bad(["select", sid, "--alt", "alt_a", "--confirm", "--reason", "r", "--at", T1], "NF-RSO-006")  # 缺 by
    bad(["select", sid, "--alt", "alt_a", "--confirm", "--reason", "r", "--by", "gpt-4", "--at", T1], "NF-RSO-006")
    bad(["select", sid, "--alt", "alt_a", "--confirm", "--reason", "r", "--by", "ai", "--at", T1], "NF-RSO-006")
    bad(["select", sid, "--alt", "alt_a", "--confirm", "--reason", "r", "--by-json", _js({"id": "x", "kind": "robot", "name": "X"}), "--at", T1], "NF-RSO-006")
    bad(["select", sid, "--alt", "alt_a", "--confirm", "--reason", "r", "--by-json", _js({"id": "auto", "kind": "human", "name": "Auto"}), "--at", T1], "NF-RSO-006")
    bad(["select", sid, "--alt", "alt_a", "--confirm", "--reason", "r", "--by-json", _js({"id": "x", "kind": "human", "name": "X", "extra": 1}), "--at", T1], "NF-RSO-006")
    # 备选不存在 / 空 alt / 坏 at / standoff 不存在
    bad(["select", sid, "--alt", "alt_z", "--confirm", "--by", "alice", "--reason", "r", "--at", T1], "NF-RSO-005")
    bad(["select", sid, "--alt", "  ", "--confirm", "--by", "alice", "--reason", "r", "--at", T1], "NF-RSO-001")
    bad(["select", sid, "--alt", "alt_a", "--confirm", "--by", "alice", "--reason", "r", "--at", "x" * 80], "NF-RSO-001")
    bad(["select", "rso_0000000000000000", "--alt", "alt_a", "--confirm", "--by", "alice", "--reason", "r", "--at", T1], "NF-RSO-005")
    bad(["select", "rso_nothex", "--alt", "alt_a", "--confirm", "--by", "alice", "--reason", "r", "--at", T1], "NF-RSO-005")
    # 合法 by-json human（带 role）可用
    ok = _ok(_cli(root, "select", sid, "--alt", "alt_b", "--confirm", "--reason", "选 B", "--at", T1,
                  "--by-json", _js({"id": "alice", "kind": "human", "name": "Alice", "role": "editor"})))
    assert ok["written"] is True and ok["alt_id"] == "alt_b"
    assert ok["selection"]["by"] == {"id": "alice", "kind": "human", "name": "Alice", "role": "editor"}
    assert ok["selection"]["previous"] is None and ok["history_count"] == 1


# --------------------------------------------------------------------------- Q10 select success + idempotent

def test_q10_select_records_selection_and_reselect_same_id_is_idempotent(tmp_path):
    root = _fresh(tmp_path)
    res = _create(root)
    sid = res["id"]
    rec0 = _read(_store_path(root, sid))
    sources0 = _sources(root)
    alt_digests = {a["id"]: digest(a) for a in rec0["alternatives"]}
    sel = _select(root, sid, "alt_a", reason="A 更贴近交付要求", by="alice", at=T1)
    _schema("nf-recipe-standoff-select.schema.json", sel)
    assert sel["already"] is False and sel["written"] is True and sel["changed"] is True
    assert sel["alt_id"] == "alt_a" and sel["alt_digest"] == alt_digests["alt_a"] and sel["previous"] is None
    assert sel["history_count"] == 1 and sel["alternative_count"] == 2 and sel["other_alternatives_count"] == 1
    cur = sel["selection"]
    assert cur["alt_id"] == "alt_a" and cur["alt_digest"] == alt_digests["alt_a"]
    assert cur["by"] == {"id": "alice", "kind": "human", "name": "alice"}
    assert cur["at"] == T1 and cur["reason"] == "A 更贴近交付要求" and cur["previous"] is None
    assert cur["selection_digest"] == digest({k: v for k, v in cur.items() if k != "selection_digest"})
    rec1 = _read(_store_path(root, sid))
    _schema("nf-recipe-standoff.schema.json", rec1)
    assert rec1["selection"] == cur and rec1["history"] == [cur]
    assert rec1["standoff_digest"] == digest({k: v for k, v in rec1.items() if k != "standoff_digest"})
    assert rec1["standoff_digest"] != rec0["standoff_digest"]
    assert rec1["alternatives"] == rec0["alternatives"]  # 其他备选原样保留
    assert [a["id"] for a in rec1["alternatives"]] == ["alt_a", "alt_b"]
    assert rec1["comparison"] == rec0["comparison"]
    assert _sources(root) == sources0
    # compare/show/list/verify 反映选择
    comp = _ok(_cli(root, "compare", sid))
    assert comp["selection_status"] == "selected" and comp["selected_alt_id"] == "alt_a"
    assert comp["selection"] == cur and comp["rows"] == rec0["comparison"]["rows"]
    assert comp["scoring"] is False and comp["ranking"] is False
    shown = _ok(_cli(root, "show", sid))
    assert shown["standoff"] == rec1 and shown["verify"]["verified"] is True
    lst = _ok(_cli(root, "list"))
    assert lst["records"][0]["selection_status"] == "selected" and lst["records"][0]["selected_alt_id"] == "alt_a"
    assert lst["records"][0]["history_count"] == 1
    ver = _ok(_cli(root, "verify", sid))
    assert ver["verified"] is True and ver["selection_digest"] == cur["selection_digest"] and ver["history_count"] == 1
    # 重选同一 alt（不同 reason/by/at）→ 幂等，字节完全不变、history 仍 1 条
    sha1 = _sha(_store_path(root, sid))
    again = _select(root, sid, "alt_a", reason="再选同 id", by="bob", at=T4)
    assert again["already"] is True and again["written"] is False and again["changed"] is False
    assert again["selection"] == cur and again["history_count"] == 1 and again["standoff_digest"] == rec1["standoff_digest"]
    assert _sha(_store_path(root, sid)) == sha1
    # 已选择的记录重复 create 同一 draft 仍幂等且保留 selection/history
    res_again = _create(root, DRAFT_TWO, at=T2, by="bob")
    assert res_again["already"] is True and res_again["selection_status"] == "selected" and res_again["selected_alt_id"] == "alt_a"
    assert res_again["standoff"]["history"] == [cur] and _sha(_store_path(root, sid)) == sha1


# --------------------------------------------------------------------------- Q11 selection change/history/others retained

def test_q11_reselect_appends_history_previous_chain_and_keeps_others(tmp_path):
    root = _fresh(tmp_path)
    res = _create(root, DRAFT_THREE)
    sid = res["id"]
    rec0 = _read(_store_path(root, sid))
    alts0 = rec0["alternatives"]
    sources0 = _sources(root)
    cmp0 = rec0["comparison"]
    s1 = _select(root, sid, "alt_b", reason="先看 B", by="alice", at=T1)
    s2 = _select(root, sid, "alt_a", reason="改选 A", by="bob", at=T2)
    assert s2["already"] is False and s2["written"] is True and s2["history_count"] == 2
    assert s2["previous"] == s1["selection"]["selection_digest"] and s2["selection"]["previous"] == s1["selection"]["selection_digest"]
    s3 = _select(root, sid, "alt_c", reason="再看 C", by="alice", at=T3)
    assert s3["history_count"] == 3 and s3["previous"] == s2["selection"]["selection_digest"]
    s4 = _select(root, sid, "alt_b", reason="回到 B", by="bob", at=T4)
    assert s4["history_count"] == 4 and s4["previous"] == s3["selection"]["selection_digest"]
    rec = _read(_store_path(root, sid))
    hist = rec["history"]
    assert [h["alt_id"] for h in hist] == ["alt_b", "alt_a", "alt_c", "alt_b"]
    assert [h["previous"] for h in hist] == [None, hist[0]["selection_digest"], hist[1]["selection_digest"], hist[2]["selection_digest"]]
    assert rec["selection"] == hist[-1] == s4["selection"]
    assert [h["reason"] for h in hist] == ["先看 B", "改选 A", "再看 C", "回到 B"]
    assert [h["by"]["id"] for h in hist] == ["alice", "bob", "alice", "bob"]
    for i, h in enumerate(hist):
        assert h["selection_digest"] == digest({k: v for k, v in h.items() if k != "selection_digest"})
        assert h["alt_digest"] == digest(next(a for a in rec["alternatives"] if a["id"] == h["alt_id"]))
    # 其他备选/记录原样保留
    assert rec["alternatives"] == alts0 and len(rec["alternatives"]) == 3
    assert [a["id"] for a in rec["alternatives"]] == ["alt_a", "alt_b", "alt_c"]
    assert rec["comparison"] == cmp0 and rec["order_id"] == ORDER_ID and rec["scoring"] is False and rec["ranking"] is False
    assert _sources(root) == sources0
    # 旧选保留、verify/show 可查
    v = _ok(_cli(root, "verify", sid))
    assert v["verified"] is True and v["history_count"] == 4 and v["selection_digest"] == hist[-1]["selection_digest"]
    shown = _ok(_cli(root, "show", sid))
    assert shown["standoff"]["history"] == hist and len(shown["standoff"]["history"]) == 4
    comp = _ok(_cli(root, "compare", sid))
    assert comp["selected_alt_id"] == "alt_b" and comp["selection_status"] == "selected"
    assert comp["rows"] == cmp0["rows"]
    # select 只改 store 一个文件且规范字节
    after = _state(root)
    base_state = _state(FX_ROOT)
    changed = {k for k in set(after) | set(base_state) if after.get(k) != base_state.get(k)}
    assert changed == {"recipe-standoffs", "recipe-standoffs/%s.json" % sid}
    assert _read(_store_path(root, sid)) == rec


# --------------------------------------------------------------------------- Q12 stale detection

def test_q12_stale_source_run_recipe_detected_zero_write(tmp_path):
    root = _fresh(tmp_path)
    res = _create(root)
    sid = res["id"]
    _select(root, sid, "alt_a", at=T1)
    path = _store_path(root, sid)
    sha0 = _sha(path)

    def assert_stale_all():
        for cmd in (("verify", sid), ("show", sid), ("compare", sid)):
            _err(_cli(root, *cmd), "NF-RSO-004")
        _err(_cli(root, "select", sid, "--alt", "alt_b", "--confirm", "--reason", "r", "--by", "alice", "--at", T2), "NF-RSO-004")
        lst = _ok(_cli(root, "list"))
        assert lst["count"] == 0 and lst["invalid_count"] == 1
        assert lst["invalid"][0]["code"] == "NF-RSO-004"
        assert _sha(path) == sha0  # 零写、不自动修复

    # 1) 改 r1/result.md
    rp = root / R1 / "result.md"
    orig = rp.read_bytes()
    rp.write_bytes(orig + "\n被改了\n".encode("utf-8"))
    assert_stale_all()
    rp.write_bytes(orig)
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # 2) 改 r2 artifact
    ap = root / R2 / "S02" / "artifact.json"
    aorig = ap.read_bytes()
    art = _read(ap)
    art["result_digest"] = "0" * 64
    ap.write_bytes(canonical_bytes(art))
    assert_stale_all()
    ap.write_bytes(aorig)
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # 3) 改 recipe
    rcp = root / RECIPE_B_REL
    corig = rcp.read_bytes()
    rdoc = _read(rcp)
    rdoc["title"] = rdoc["title"] + "（改）"
    rcp.write_bytes(canonical_bytes(rdoc))
    assert_stale_all()
    rcp.write_bytes(corig)
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # 4) 删 recipe
    rcp.unlink()
    assert_stale_all()
    rcp.write_bytes(corig)
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # 5) 移走 run 目录（缺失）
    backup = tmp_path / "backup-r1"
    shutil.move(str(root / R1), str(backup))
    assert_stale_all()
    shutil.move(str(backup), str(root / R1))
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # 恢复后 select 仍可进行，previous 链正确
    s = _ok(_cli(root, "select", sid, "--alt", "alt_b", "--confirm", "--reason", "恢复后改选", "--by", "alice", "--at", T2))
    assert s["history_count"] == 2 and s["previous"] != ""


# --------------------------------------------------------------------------- Q13 tamper matrix

def test_q13_tamper_matrix_detected_no_auto_repair(tmp_path):
    root = _fresh(tmp_path)
    res = _create(root)
    sid = res["id"]
    _select(root, sid, "alt_a", at=T1)
    path = _store_path(root, sid)
    clean = _read(path)
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    v = Draft202012Validator(_read(RS_SCHEMA_DIR / "nf-recipe-standoff.schema.json"))

    def expect_003(mutated: dict, label: str):
        _dump(path, mutated)
        before = path.read_bytes()
        env = _err(_cli(root, "verify", sid), "NF-RSO-003")
        assert path.read_bytes() == before, (label, "verify 不得自动修复/改写")
        path.write_bytes(canonical_bytes(clean))
        assert _ok(_cli(root, "verify", sid))["verified"] is True

    def noresign(mut: dict) -> dict:
        return mut

    cases = []
    m = copy.deepcopy(clean); m["alternatives"][0]["run"]["digest"] = "0" * 64; cases.append(("alt.run.digest", m))
    m = copy.deepcopy(clean); m["alternatives"][1]["recipe"]["digest"] = "0" * 64; cases.append(("alt.recipe.digest", m))
    m = copy.deepcopy(clean); m["alternatives"][0]["steps"][0]["params"] = {"style": "plain", "tone": "hacked"}; cases.append(("alt.steps.params", m))
    m = copy.deepcopy(clean); m["alternatives"][0]["outputs_digest"] = "0" * 64; cases.append(("alt.outputs_digest", m))
    m = copy.deepcopy(clean); m["alternatives"][0]["run"]["path"] = "runs/po_standoff-demo/r2"; cases.append(("alt.run.path", m))
    m = copy.deepcopy(clean); m["comparison"]["rows"][0]["values"]["alt_b"] = "hacked"; cases.append(("row.values", m))
    m = copy.deepcopy(clean); m["comparison"]["rows"][0]["equal"] = False; cases.append(("row.equal", m))
    m = copy.deepcopy(clean); m["comparison"]["rows"][0]["source_refs"] = []; cases.append(("row.source_refs.empty", m))
    m = copy.deepcopy(clean); m["comparison"]["rows"][-1]["source_refs"][0]["value_digest"] = "0" * 64; cases.append(("ref.value_digest", m))
    m = copy.deepcopy(clean); m["comparison"]["rows"][-1]["source_refs"][0]["pointer"] = "/nope"; cases.append(("ref.pointer", m))
    m = copy.deepcopy(clean); m["comparison"]["equal_count"] += 1; cases.append(("comparison.equal_count", m))
    m = copy.deepcopy(clean); m["selection"]["alt_id"] = "alt_b"; cases.append(("selection.alt_id", m))
    m = copy.deepcopy(clean); m["selection"]["reason"] = "被改"; cases.append(("selection.reason", m))
    m = copy.deepcopy(clean); m["selection"]["by"]["id"] = "mallory"; cases.append(("selection.by", m))
    m = copy.deepcopy(clean); m["selection"]["at"] = T4; cases.append(("selection.at", m))
    m = copy.deepcopy(clean); m["history"][0]["previous"] = "0" * 64; cases.append(("history.previous", m))
    m = copy.deepcopy(clean); m["history"] = []; cases.append(("history.empty", m))
    m = copy.deepcopy(clean); m["order_id"] = "po_other-demo"; cases.append(("order_id", m))
    m = copy.deepcopy(clean); m["base_inputs_digest"] = "0" * 64; cases.append(("base_inputs_digest", m))
    m = copy.deepcopy(clean); m["extra"] = 1; cases.append(("extra field", m))
    m = copy.deepcopy(clean); m["id"] = "rso_" + "0" * 16; cases.append(("id", m))
    for label, mut in cases:
        # 不改摘要：standoff_digest 不能复算 → 003（schema 先抓 extra 等同样是 003）
        expect_003(mut, label)

    # 重签 standoff_digest 但未同步嵌套摘要 → 仍然 003
    m = copy.deepcopy(clean); m["selection"]["alt_id"] = "alt_b"; expect_003(_resign(m), "resign selection.alt_id")
    m = copy.deepcopy(clean); m["comparison"]["rows"][2]["values"]["alt_a"] = "hacked"; expect_003(_resign(m), "resign row values")
    m = copy.deepcopy(clean); m["alternatives"][0]["steps"][0]["params"] = {"style": "plain", "tone": "hacked"}; expect_003(_resign(m), "resign step params")
    m = copy.deepcopy(clean); m["scoring"] = True; expect_003(_resign(m), "scoring true resign")
    m = copy.deepcopy(clean); m["ranking"] = True; expect_003(_resign(m), "ranking true resign")
    m = copy.deepcopy(clean); m["comparison"]["rows"][2]["source_refs"][0]["pointer"] = "/nope"; expect_003(_resign(m), "resign ref pointer")
    m = copy.deepcopy(clean); m["comparison"]["rows"][2]["source_refs"][0]["file_digest"] = "0" * 64; expect_003(_resign(m), "resign ref file_digest")
    m = copy.deepcopy(clean); m["by"]["kind"] = "machine"; expect_003(_resign(m), "creator by kind")

    # 重签嵌套摘要＋standoff_digest 但语义链不成立 → 003
    m = copy.deepcopy(clean); m["selection"]["alt_digest"] = "0" * 64
    m["selection"]["selection_digest"] = digest({k: v for k, v in m["selection"].items() if k != "selection_digest"})
    m["history"] = [copy.deepcopy(m["selection"])]
    expect_003(_resign(m), "resealed selection.alt_digest")
    m = copy.deepcopy(clean); m["history"][0]["previous"] = "0" * 64
    m["history"][0]["selection_digest"] = digest({k: v for k, v in m["history"][0].items() if k != "selection_digest"})
    m["selection"] = copy.deepcopy(m["history"][0])
    expect_003(_resign(m), "resealed history.previous")
    m = copy.deepcopy(clean); m["selection"]["alt_id"] = "alt_z"
    m["selection"]["selection_digest"] = digest({k: v for k, v in m["selection"].items() if k != "selection_digest"})
    m["history"] = [copy.deepcopy(m["selection"])]
    expect_003(_resign(m), "resealed unknown alt")
    # 重签 alt.run.digest + standoff_digest → id 的确定性派生不符（tamper）→ 003
    m = copy.deepcopy(clean); m["alternatives"][0]["run"]["digest"] = "0" * 64
    _dump(path, _resign(m))
    _err(_cli(root, "verify", sid), "NF-RSO-003")
    path.write_bytes(canonical_bytes(clean))
    # 坏 JSON
    path.write_bytes(b"{not json")
    _err(_cli(root, "verify", sid), "NF-RSO-003")
    lst = _ok(_cli(root, "list"))
    assert lst["count"] == 0 and lst["invalid_count"] == 1 and lst["invalid"][0]["code"] == "NF-RSO-003"
    path.write_bytes(canonical_bytes(clean))
    assert _ok(_cli(root, "verify", sid))["verified"] is True
    # 选择历史被删但保留 selection / selection 清空但 history 仍在（重签）→ 003
    m = copy.deepcopy(clean); m["history"] = []
    expect_003(_resign(m), "history removed selection kept")
    m = copy.deepcopy(clean); m["selection"] = None
    expect_003(_resign(m), "selection null history kept")


# --------------------------------------------------------------------------- Q14 CLI/human/determinism/perf/regression

def test_q14_cli_human_determinism_performance_and_regression(tmp_path):
    # 空 store list 只读零写不建目录
    empty = _fresh(tmp_path, "empty")
    st = _state(empty)
    l0 = _ok(_cli(empty, "list"))
    assert l0["count"] == 0 and l0["invalid_count"] == 0 and l0["records"] == [] and l0["invalid"] == []
    _schema("nf-recipe-standoff-list.schema.json", l0)
    assert _state(empty) == st and not (empty / "recipe-standoffs").exists()
    # 未知/非法 id → 005
    for cmd in ("show", "verify", "compare"):
        _err(_cli(empty, cmd, "rso_0000000000000000"), "NF-RSO-005")
        _err(_cli(empty, cmd, "not-an-id"), "NF-RSO-005")
    # --root 后置（leaf 上）也可用
    r = run_cli("--json", "recipe-standoff", "list", "--root", str(empty))
    assert r.envelope()["ok"] is True

    # 两个独立副本走同一流程 → id/digest/字节一致
    results = []
    roots = []
    for name in ("a", "b"):
        root = tmp_path / name / "root"
        shutil.copytree(FX_ROOT, root)
        cr = _create(root, DRAFT_TWO, by="alice", at=T0)
        comp = _ok(_cli(root, "compare", cr["id"]))
        s1 = _select(root, cr["id"], "alt_a", reason="A", by="alice", at=T1)
        s2 = _select(root, cr["id"], "alt_b", reason="B", by="bob", at=T2)
        s3 = _select(root, cr["id"], "alt_b", reason="B again", by="alice", at=T3)
        ver = _ok(_cli(root, "verify", cr["id"]))
        sho = _ok(_cli(root, "show", cr["id"]))
        lst = _ok(_cli(root, "list"))
        results.append({"cr": cr, "comp": comp, "s1": s1, "s2": s2, "s3": s3, "ver": ver, "sho": sho, "lst": lst})
        roots.append(root)
    a, b = results
    assert a["cr"]["id"] == b["cr"]["id"] and a["cr"]["standoff_digest"] == b["cr"]["standoff_digest"]
    assert a["cr"]["standoff"] == b["cr"]["standoff"] and a["cr"]["columns"] == b["cr"]["columns"]
    assert a["comp"]["comparison_digest"] == b["comp"]["comparison_digest"] and a["comp"]["rows"] == b["comp"]["rows"]
    assert a["s1"]["selection"]["selection_digest"] == b["s1"]["selection"]["selection_digest"]
    assert a["s2"]["selection"]["selection_digest"] == b["s2"]["selection"]["selection_digest"]
    assert a["s3"]["already"] is True and b["s3"]["already"] is True
    assert a["s3"]["standoff_digest"] == b["s3"]["standoff_digest"] == a["s2"]["standoff_digest"]
    assert a["ver"]["verify_digest"] == b["ver"]["verify_digest"]
    assert a["sho"]["show_digest"] == b["sho"]["show_digest"]
    assert a["lst"]["records"] == b["lst"]["records"]
    pa = roots[0] / "recipe-standoffs" / (a["cr"]["id"] + ".json")
    pb = roots[1] / "recipe-standoffs" / (b["cr"]["id"] + ".json")
    assert pa.read_bytes() == pb.read_bytes()

    # human 输出（不含 --json）
    root = _fresh(tmp_path, "human")
    hc = _cli(root, "create", _js(DRAFT_TWO), "--by", "alice", "--at", T0, human=True)
    assert hc.returncode == 0 and "scoring=false" in hc.stdout and "ranking=false" in hc.stdout
    assert "alt_a" in hc.stdout and "alt_b" in hc.stdout and "already=false" in hc.stdout
    sid = _ok(_cli(root, "create", _js(DRAFT_TWO), "--by", "alice", "--at", T0))["id"]
    hcomp = _cli(root, "compare", sid, human=True)
    assert hcomp.returncode == 0 and "scoring=false" in hcomp.stdout and "ranking=false" in hcomp.stdout
    assert "DIFF" in hcomp.stdout and "$.outputs.result" in hcomp.stdout and "alt_a" in hcomp.stdout and "alt_b" in hcomp.stdout
    assert "equal rows" in hcomp.stdout
    hsel = _cli(root, "select", sid, "--alt", "alt_a", "--confirm", "--reason", "人看着选", "--by", "alice", "--at", T1, human=True)
    assert hsel.returncode == 0 and "alt=alt_a" in hsel.stdout and "already=false" in hsel.stdout and "previous=-" in hsel.stdout
    hver = _cli(root, "verify", sid, human=True)
    assert hver.returncode == 0 and "verified=true" in hver.stdout and "scoring=false" in hver.stdout and "ranking=false" in hver.stdout
    hshow = _cli(root, "show", sid, human=True)
    assert hshow.returncode == 0 and "show " in hshow.stdout and "alt_id=alt_a" in hshow.stdout
    hlist = _cli(root, "list", human=True)
    assert hlist.returncode == 0 and sid in hlist.stdout and "selection=selected(alt_a)" in hlist.stdout

    # 引擎 15 轮只读（verify+compare+show+list）< 15s
    root = roots[0]
    rid = a["cr"]["id"]

    def _engine_round():
        t0 = time.perf_counter()
        for _ in range(15):
            assert rs.verify_standoff(root, rid)["verified"] is True
            assert rs.compare_standoff(root, rid)["row_count"] == 35
            assert rs.show_standoff(root, rid)["id"] == rid
            assert rs.list_standoffs(root)["count"] == 1
        return [time.perf_counter() - t0]

    perf_results = perf_gate.measure(_engine_round, [
        {"id": "v7_20.engine_15_rounds.sum", "budget_ms": 15000.0, "metric": "sum"},
    ], unit="s")
    # CLI 主流程（create→compare→verify→select→show→list）< 30s
    cli_state = {"n": 0}

    def _cli_round():
        cli_state["n"] += 1
        cli_root = _fresh(tmp_path, f"perf{cli_state['n']}")
        t0 = time.perf_counter()
        cr = _create(cli_root, DRAFT_TWO, at=T0)
        _ok(_cli(cli_root, "compare", cr["id"]))
        _ok(_cli(cli_root, "verify", cr["id"]))
        _select(cli_root, cr["id"], "alt_b", at=T1)
        _ok(_cli(cli_root, "show", cr["id"]))
        _ok(_cli(cli_root, "list"))
        return [time.perf_counter() - t0]

    perf_results += perf_gate.measure(_cli_round, [
        {"id": "v7_20.cli_main_flow.sum", "budget_ms": 30000.0, "metric": "sum"},
    ], unit="s")
    # 回归：V7-14/V7-17/V7-19 CLI 与 schema 计数
    for legacy in ("debug-session", "slot-candidates", "recipe-change-impact", "run-replay"):
        r = run_cli(legacy, "--help")
        assert r.returncode == 0 and legacy in r.stdout, legacy
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    perf_gate.enforce(perf_results)
