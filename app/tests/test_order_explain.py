"""V6-03：order run --spec/--inputs 生成 provenance，order explain 来源卡/覆盖/状态/篡改/过期。"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import jsonschema

from conftest import REPO, run_cli

AT = "2026-12-15T20:00:00+08:00"
TEXTS = {"SLT-01": "法师", "SLT-02": "塔", "SLT-03": "正文内容。"}
PROV_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-provenance.schema.json").read_text(encoding="utf-8"))
CARD_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-source-card.schema.json").read_text(encoding="utf-8"))


def _canon_bytes(v) -> bytes:
    import sys
    if str(REPO / "app" / "cli") not in sys.path:
        sys.path.insert(0, str(REPO / "app" / "cli"))
    from nf_app.canonical import canonical_bytes
    return canonical_bytes(v)


def _spec() -> dict:
    return {
        "schema": "nf-md-spec/1", "id": "demo-spec", "title": "演示规范", "domain": "demo",
        "version": "1.0.0", "heading_level": 2,
        "sections": [
            {"id": "SEC-01", "title": "开场", "order": 1, "required": True, "slots": ["SLT-01", "SLT-02"]},
            {"id": "SEC-02", "title": "正文", "order": 2, "required": True, "slots": ["SLT-03"]},
        ],
        "slots": [
            {"id": "SLT-01", "name": "角色", "section": "SEC-01", "kind": "text", "required": True, "constraints": [{"op": "min_chars", "value": 1}], "examples": [], "acceptance": ["A-01"], "budget": {"max_chars": 200}},
            {"id": "SLT-02", "name": "地点", "section": "SEC-01", "kind": "text", "required": False, "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 200}},
            {"id": "SLT-03", "name": "正文", "section": "SEC-02", "kind": "code", "required": True, "lang": "text", "constraints": [{"op": "non_empty"}], "examples": [], "acceptance": [], "budget": {"max_chars": 2000}},
        ],
        "constraints": [],
        "acceptance": [{"id": "A-01", "description": "角色名非空", "severity": "error"}],
        "references": [{"kind": "protocol", "ref": "demo-proto", "digest": "b" * 64}],
    }


def _plan() -> dict:
    p = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [
            {"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "mod-a", "weight": 40,
             "inputs": ["SLT-01", "SLT-02", "tone"], "outputs": ["SLT-01", "SLT-02"], "params": {"tone": "冷静"}},
            {"id": "S02", "node": "N03", "stage": "N01", "executor": "module", "module": "mod-b", "weight": 30,
             "inputs": ["SLT-01", "tone"], "outputs": ["SLT-03"]},
            {"id": "S03", "node": "N04", "stage": "N01", "executor": "gate", "weight": 10,
             "inputs": ["SLT-03"], "outputs": [], "gate": {"prompt": "确认可用？", "block_on": "always"}},
        ],
        "modules": [{"id": "mod-a", "version": "1.0.0", "digest": "a" * 64},
                    {"id": "mod-b", "version": "1.0.0", "digest": "c" * 64}],
        "assets": [{"key": "tone", "version": "1.0.0", "digest": "d" * 64}],
        "slots": ["SLT-01", "SLT-02", "SLT-03"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
    }
    p["digest"] = hashlib.sha256(_canon_bytes(p)).hexdigest()
    return p


def _w(path: Path, obj) -> Path:
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def _make_order(home: Path, tmp_path: Path, order_id="po_expl-0001", contracts: dict | None = None) -> None:
    inputs = [{"slot": k, "uri": f"{k}.md", "digest": hashlib.sha256(v.encode("utf-8")).hexdigest(), "kind": "text"} for k, v in TEXTS.items()]
    if contracts:
        for row in inputs:
            if row["slot"] in contracts:
                row["contract"] = contracts[row["slot"]]
    patch = {"inputs": inputs,
             "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64},
             "parameters": {"language": "zh-CN"},
             "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
             "gates": [{"id": "preflight", "mode": "block"}]}
    p = _w(tmp_path / "order_patch.json", patch)
    env = run_cli("order", "new", "--legacy", "--root", str(home), "--id", order_id, "--title", "解释单",
                  "--from", str(p), "--at", AT, "--json").envelope()
    assert env["ok"], env
    env = run_cli("order", "release", order_id, "--root", str(home), "--at", AT, "--json").envelope()
    assert env["ok"], env


def _run_with_spec(home: Path, tmp_path: Path, plan: dict | None = None, order_id="po_expl-0001", extra=()):
    plan = plan or _plan()
    _w(tmp_path / "plan.json", plan)
    _w(tmp_path / "spec.json", _spec())
    _w(tmp_path / "inputs.json", TEXTS)
    return run_cli("order", "run", order_id, "--root", str(home), "--plan", str(tmp_path / "plan.json"),
                   "--spec", str(tmp_path / "spec.json"), "--inputs", str(tmp_path / "inputs.json"),
                   *extra, "--at", AT, "--json")


def test_order_run_with_spec_writes_provenance_and_explain_returns_source_card(tmp_path: Path):
    home = tmp_path / "home"
    _make_order(home, tmp_path)
    env = _run_with_spec(home, tmp_path).envelope()
    assert env["ok"], env
    run_dir = Path(env["result"]["run_dir"])
    for name in ("provenance.json", "result.md", "result.meta.json"):
        assert (run_dir / name).is_file(), name
    prov = json.loads((run_dir / "provenance.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(PROV_SCHEMA).validate(prov)
    assert prov["schema"] == "nf-provenance/1"
    assert len(prov["fragments"]) == 3
    assert prov["run_id"] == env["result"]["run"]["run_id"]
    assert prov["plan_digest"] == env["result"]["run"]["plan_digest"]
    assert prov["artifact_digest"] == hashlib.sha256((run_dir / "result.md").read_bytes()).hexdigest()
    # coverage = 3/3，unexplained=0
    cov = run_cli("order", "explain", "po_expl-0001", "--root", str(home), "--run", "latest",
                  "--list", "--json").envelope()
    assert cov["ok"], cov
    c = cov["result"]
    assert c["schema"] == "nf-explain-coverage/1"
    assert c["total"] == 3 and c["explained"] == 3 and c["unexplained"] == []
    assert c["provenance_digest"] == prov["provenance_digest"]
    # 来源卡六类字段 + 同一个 provenance_digest
    fid = prov["fragments"][0]["fragment_id"]
    env = run_cli("order", "explain", "po_expl-0001", "--root", str(home), "--run", "latest",
                  "--fragment", fid, "--json").envelope()
    assert env["ok"], env
    card = env["result"]
    assert card["schema"] == "nf-source-card/1"
    jsonschema.Draft202012Validator(CARD_SCHEMA).validate(card)
    assert card["fragment_id"] == fid
    assert card["provenance_digest"] == prov["provenance_digest"]
    assert card["slots"][0]["slot"] == "SLT-01"
    assert card["module"]["id"] == "mod-a"
    assert any(a["key"] == "tone" for a in card["assets"])
    assert any(v["name"] == "tone" for v in card["variables"])
    assert card["transforms"][0]["step"] == "S01"
    assert card["gate"] is None
    kinds = {l["kind"] for l in card["links"]}
    assert {"order", "plan", "input", "module", "asset", "variable", "activity", "fragment"} <= kinds, kinds
    # 每个 link 的 ref 都能在对应文档里解析（零悬挂）
    order_doc = json.loads((home / "orders" / "po_expl-0001.json").read_text(encoding="utf-8"))
    docs = {"order": order_doc, "plan": _plan(), "provenance": prov}

    def _resolve(doc, ref):
        assert ref == "$" or ref.startswith("$."), ref
        if ref == "$":
            return doc
        cur = doc
        for part in ref[2:].split("."):
            if "[" in part:
                name, rest = part.split("[", 1)
                if name:
                    cur = cur[name]
                cur = cur[int(rest.rstrip("]"))]
            else:
                cur = cur[part]
        return cur

    for l in card["links"]:
        _resolve(docs[l["doc"]], l["ref"])
    # 人读首行也有「来源卡」
    human = run_cli("order", "explain", "po_expl-0001", "--root", str(home), "--fragment", fid).stdout
    assert "来源卡" in human
    # explain-check 通过
    chk = run_cli("order", "explain-check", "po_expl-0001", "--root", str(home), "--json").envelope()
    assert chk["ok"] and chk["result"]["ok"] is True and chk["result"]["verdict"] == "pass", chk
    # state 解释：awaiting_gate 停在 S03
    st = run_cli("order", "explain", "po_expl-0001", "--root", str(home), "--state", "--json").envelope()
    assert st["ok"], st
    assert st["result"]["schema"] == "nf-state-explanation/1"
    assert st["result"]["blocked_step"]["step"] == "S03"
    assert st["result"]["blocked_step"]["prompt"] == "确认可用？"
    assert st["result"]["produced_steps"] == ["S01", "S02"]
    assert st["result"]["not_produced_steps"] == ["S03"]


def test_explain_detects_tamper_missing_and_stale(tmp_path: Path):
    home = tmp_path / "home"
    _make_order(home, tmp_path)
    env = _run_with_spec(home, tmp_path).envelope()
    run_dir = Path(env["result"]["run_dir"])
    prov_path = run_dir / "provenance.json"
    prov = json.loads(prov_path.read_text(encoding="utf-8"))
    fid = prov["fragments"][0]["fragment_id"]
    # 改 provenance_digest → explain 报 NF-EXPL-002
    bad = json.loads(json.dumps(prov)); bad["provenance_digest"] = "0" * 64
    prov_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    e = run_cli("order", "explain-check", "po_expl-0001", "--root", str(home), "--json")
    assert e.returncode != 0 and e.json()["error"]["code"] == "NF-EXPL-002", e.json()
    # explain-check CLI 也会失败（错误码来自 issue）
    e2 = run_cli("order", "explain-check", "po_expl-0001", "--root", str(home), "--json")
    assert e2.returncode != 0, e2.stdout
    # 恢复，然后问不存在的 fragment → NF-EXPL-006
    prov_path.write_text(json.dumps(prov, ensure_ascii=False), encoding="utf-8")
    e3 = run_cli("order", "explain", "po_expl-0001", "--root", str(home), "--fragment", "frag_0000000000000000", "--json")
    assert e3.returncode != 0 and e3.json()["error"]["code"] == "NF-EXPL-006"
    # order 改 revision → stale NF-EXPL-003
    rv = run_cli("order", "revise", "po_expl-0001", "--root", str(home), "--at", AT, "--json").envelope()
    assert rv["ok"], rv
    e4 = run_cli("order", "explain", "po_expl-0001", "--root", str(home), "--list", "--json")
    assert e4.returncode != 0 and e4.json()["error"]["code"] == "NF-EXPL-003", e4.json()


def test_multi_source_card_keeps_all_used_and_build_fails_without_source(tmp_path: Path):
    home = tmp_path / "home"
    _make_order(home, tmp_path)
    env = _run_with_spec(home, tmp_path).envelope()
    run_dir = Path(env["result"]["run_dir"])
    prov = json.loads((run_dir / "provenance.json").read_text(encoding="utf-8"))
    # SLT-03 的片段由 S02 生成：used = SLT-01 + asset tone + order 参数 language（不只第一个）
    f3 = [f for f in prov["fragments"] if f["generated_by"] == "act:S02"][0]
    card = run_cli("order", "explain", "po_expl-0001", "--root", str(home), "--fragment", f3["fragment_id"], "--json").json()["result"]
    assert any(s["slot"] == "SLT-01" for s in card["slots"])
    assert any(a["key"] == "tone" for a in card["assets"])
    assert any(v["name"] == "language" for v in card["variables"])
    # 无源 → NF-EXPL-001，且在写 run_dir 之前失败（不落半份产物）
    bad = _plan()
    bad["steps"][0]["outputs"] = ["outline"]
    bad["steps"][0]["produces"] = ["outline"]
    bad["digest"] = hashlib.sha256(_canon_bytes({k: v for k, v in bad.items() if k != "digest"})).hexdigest()
    e = _run_with_spec(home, tmp_path, bad)
    assert e.returncode != 0 and e.json()["error"]["code"] == "NF-EXPL-001", e.json()
    runs = home / "runs" / "po_expl-0001"
    pd = list(runs.glob("*/provenance.json")) if runs.exists() else []
    assert len(pd) == 1, "只有先前成功那一个 provenance；失败不落半份"


def test_run_without_spec_has_no_provenance_and_explain_says_so(tmp_path: Path):
    home = tmp_path / "home"
    _make_order(home, tmp_path)
    _w(tmp_path / "plan.json", _plan())
    env = run_cli("order", "run", "po_expl-0001", "--root", str(home), "--plan", str(tmp_path / "plan.json"),
                  "--at", AT, "--json").envelope()
    assert env["ok"], env
    e = run_cli("order", "explain", "po_expl-0001", "--root", str(home), "--list", "--json")
    assert e.returncode != 0 and e.json()["error"]["code"] == "NF-EXPL-007", e.json()


def test_order_run_reenter_asset_opt_in_creates_candidate_only(tmp_path: Path):
    home = tmp_path / "home"
    _make_order(home, tmp_path)
    env = _run_with_spec(home, tmp_path, extra=("--reenter-asset", "nf.asset.text@1")).envelope()
    assert env["ok"], env
    reentry = env["result"]["reentry"]
    assert reentry["schema"] == "nf-asset-ledger-entry/1"
    assert reentry["status"] == "candidate"
    aid = reentry["id"]
    assert aid.startswith("a_art-")
    rec = reentry["record"]
    assert rec["status"] == "candidate"
    assert rec["interfaces"]["provides"][0]["contract"] == "nf.asset.text@1"
    assert rec["provenance"]["derived_from"]["run_id"] == env["result"]["run"]["run_id"]
    assert rec["size"] == len((Path(env["result"]["run_dir"]) / "result.md").read_bytes())
    assert (home / "asset-ledger" / "candidate" / f"{aid}.json").is_file()
    assert not (home / "asset-ledger" / "accepted").exists()
    # 仍只是 candidate：路由 requirement 不能被它满足
    prov_route = run_cli("dev", "run", "--op", "port-route", "--input",
                         json.dumps({"root": str(home), "requirements": [{"contract": "nf.asset.text@1"}]}),
                         "--json").envelope()
    assert prov_route["ok"], prov_route
    assert prov_route["result"]["routable"] is False


def test_order_run_reenter_asset_requires_spec_before_any_write(tmp_path: Path):
    home = tmp_path / "home"
    _make_order(home, tmp_path)
    _w(tmp_path / "plan.json", _plan())
    env = run_cli("order", "run", "po_expl-0001", "--root", str(home), "--plan", str(tmp_path / "plan.json"),
                  "--reenter-asset", "nf.asset.text@1", "--at", AT, "--json").envelope()
    assert env["ok"] is False and env["error"]["code"] == "NF-E-003"
    assert "--spec" in env["error"]["message"]
    assert not (home / "runs").exists()
    bad = _run_with_spec(home, tmp_path, extra=("--reenter-asset", "not-a-contract")).envelope()
    assert bad["ok"] is False and bad["error"]["code"] == "NF-E-003"
    assert not (home / "runs").exists()
    assert not (home / "asset-ledger").exists()


def test_order_run_reenter_from_order_uses_unique_input_contract(tmp_path: Path):
    home = tmp_path / "home"
    _make_order(home, tmp_path, contracts={"SLT-01": "nf.asset.text@1"})
    env = _run_with_spec(home, tmp_path, extra=("--reenter-from-order",)).envelope()
    assert env["ok"], env
    reentry = env["result"]["reentry"]
    assert reentry["schema"] == "nf-asset-ledger-entry/1" and reentry["status"] == "candidate"
    assert reentry["record"]["interfaces"]["provides"][0]["contract"] == "nf.asset.text@1"
    home2 = tmp_path / "home2"
    _make_order(home2, tmp_path, order_id="po_expl-0002", contracts={"SLT-01": "nf.asset.text@1", "SLT-02": "nf.asset.image@1"})
    bad = _run_with_spec(home2, tmp_path, order_id="po_expl-0002", extra=("--reenter-from-order",)).envelope()
    assert bad["ok"] is False and bad["error"]["code"] == "NF-E-003"
    assert "多个不同 contract" in bad["error"]["message"]
    assert not (home2 / "runs").exists()
    home3 = tmp_path / "home3"
    _make_order(home3, tmp_path, order_id="po_expl-0003")
    bad2 = _run_with_spec(home3, tmp_path, order_id="po_expl-0003", extra=("--reenter-from-order",)).envelope()
    assert bad2["ok"] is False and bad2["error"]["code"] == "NF-E-003"
    assert "没有声明任何 contract" in bad2["error"]["message"]
    assert not (home3 / "runs").exists()

def test_order_run_reenter_flags_are_mutually_exclusive(tmp_path: Path):
    home = tmp_path / "home"
    _make_order(home, tmp_path, contracts={"SLT-01": "nf.asset.text@1"})
    bad = _run_with_spec(home, tmp_path, extra=("--reenter-asset", "nf.asset.text@1", "--reenter-from-order")).envelope()
    assert bad["ok"] is False and bad["error"]["code"] == "NF-E-003"
    assert not (home / "runs").exists()
    assert not (home / "asset-ledger").exists()
