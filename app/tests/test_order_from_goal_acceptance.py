"""V6-06 S5：14 道验收题的机检补充（证据闭合 / 可撤销 / 防错 / 过期 / 三面同一）。"""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path

from conftest import REPO, run_cli

AT = "2026-12-16T12:00:00+08:00"


def _spec() -> dict:
    return {
        "schema": "nf-md-spec/1", "id": "goal-acc", "title": "验收目标", "domain": "demo",
        "version": "1.0.0", "heading_level": 1,
        "sections": [
            {"id": "SEC-01", "title": "产品概览", "order": 1, "required": True, "slots": ["SLT-01"]},
            {"id": "SEC-02", "title": "功能清单", "order": 2, "required": True, "slots": ["SLT-02"]},
        ],
        "slots": [
            {"id": "SLT-01", "name": "产品摘要", "section": "SEC-01", "kind": "text", "required": True,
             "constraints": [{"op": "min_chars", "value": 1}], "examples": [], "acceptance": ["A-01"],
             "budget": {"max_chars": 200}},
            {"id": "SLT-02", "name": "功能列表", "section": "SEC-02", "kind": "list", "required": False,
             "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 600}},
        ],
        "constraints": [], "acceptance": [{"id": "A-01", "description": "每章至少一段", "severity": "error"}],
        "references": [],
    }


SAMPLE = "# 产品概览\n\nX 产品是一款……\n\n# 功能清单\n\n- 功能 A\n- 功能 B\n"


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _proposal(core: Path, **over) -> dict:
    req = {"sample": SAMPLE, "sample_name": "sample.md", "spec": _spec()}
    req.update(over)
    env = _call(core, "order-from-goal", req)
    assert env["exit"] == 0, env
    return env["result"]


def test_q1_q2_q3_q8_evidence_contract_and_mapping(core):
    p = _proposal(core)
    assert p["schema"] == "nf-order-proposal/1"
    reqs = p["requirements"]
    ids = {r["id"] for r in reqs}
    kinds = {r["kind"] for r in reqs}
    assert {"structure", "slot", "acceptance"} <= kinds
    for r in reqs:
        assert r["statement"].strip() and r["verification"].strip()
        assert r["origin"] in ("observed", "declared", "inferred")
        assert r["status"] in ("proposed", "confirmed", "rejected", "unknown")
        assert r["path"].startswith("$")
        assert r["evidence"], "无 evidence 的不应被写成 proposed requirement"
        for e in r["evidence"]:
            assert e["kind"] in ("quote", "spec_pointer", "measure")
            assert e["ref"].strip()
    # spec 的每个 slot 至少映射进 requirements
    for slot in _spec()["slots"]:
        assert any(slot["id"] in r["statement"] for r in reqs), slot["id"]
    # acceptance 也映射
    assert any("A-01" in r["statement"] for r in reqs)
    # 要准备什么清单有必填/可选/hint/why/来源，digest 全 null
    ins = p["inputs_needed"]
    assert {i["slot"] for i in ins} == {"SLT-01", "SLT-02"}
    for i in ins:
        assert isinstance(i["required"], bool)
        assert i["kind"] in ("file", "text", "dataset", "url")
        assert i["hint"].strip() and i["why"].strip()
        assert i["digest"] is None
        assert i["source"] in ("declared", "observed", "inferred", "unknown")
    # q8: 来源可点回 —— 每条 requirement 的 evidence ref/path 都非空，无悬空引用
    assert all(r["evidence"] for r in reqs)


def test_q7_q12_edits_are_reversible_and_errors_do_not_lose_input(core):
    p = _proposal(core)
    rid = p["requirements"][0]["id"]
    old_stmt = p["requirements"][0]["statement"]
    e1 = _call(core, "order-proposal-edit", {"proposal": p, "edits": [
        {"op": "set_requirement", "id": rid, "statement": "临时改写"}]})
    assert e1["exit"] == 0
    p1 = e1["result"]
    assert p1["proposal_digest"] != p["proposal_digest"]
    # 撤销：改回原 statement → digest 回到原值（确定性）
    e2 = _call(core, "order-proposal-edit", {"proposal": p1, "edits": [
        {"op": "set_requirement", "id": rid, "statement": old_stmt}]})
    assert e2["exit"] == 0
    assert e2["result"]["proposal_digest"] == p["proposal_digest"]
    # 错误有 code/fix/path，且输入 proposal 不变
    before = json.dumps(p, sort_keys=True)
    bad = _call(core, "order-proposal-edit", {"proposal": p, "edits": [{"op": "nope"}]})
    assert bad["exit"] == 1 and bad["error"]["code"] == "NF-GOAL-006"
    assert bad["error"]["fix"].strip()
    assert json.dumps(p, sort_keys=True) == before
    # 未确认时建单被拒，且没把半份东西写到 store（纯核心）
    g = _call(core, "order-from-proposal", {"proposal": p, "id": "po_acc-goal-1", "at": AT})
    assert g["exit"] == 1 and g["error"]["code"] == "NF-GOAL-005"


def test_q9_conflict_ambiguity_and_q10_determinism_stale(core):
    bad = "# 完全不同的标题\n\n……\n\n# 功能清单\n\n……\n"
    p = _proposal(core, sample=bad)
    assert any(g["kind"] == "conflict" for g in p["gaps"])
    # 重复标题 → ambiguous
    p2 = _proposal(core, sample="# 同名\n\n甲\n\n# 同名\n\n乙\n")
    assert any(g["kind"] == "ambiguous" for g in p2["gaps"])
    # determinism
    a = _proposal(core)
    b = _proposal(core)
    assert a["proposal_digest"] == b["proposal_digest"]
    assert a == b
    # 改 spec → digest 变
    sp = _spec()
    c = _proposal(core, spec=sp, sample=SAMPLE)
    sp2 = copy.deepcopy(_spec())
    sp2["sections"][0]["title"] = "产品概览改名"
    d = _proposal(core, spec=sp2, sample="# 产品概览改名\n\nX\n\n# 功能清单\n\n- A\n")
    assert c["proposal_digest"] != d["proposal_digest"]
    # stale：原 confirmed 提案带新 sample 建单 → NF-GOAL-004
    conf = _call(core, "order-proposal-edit", {"proposal": c, "edits": [{"op": "confirm_all"}]})["result"]
    stale = _call(core, "order-from-proposal", {"proposal": conf, "id": "po_acc-goal-2", "at": AT,
                                                "sample": "# 改了\n\n……\n"})
    assert stale["exit"] == 3 and stale["error"]["code"] == "NF-GOAL-004"


def test_q5_q6_q11_q13_candidate_build_and_three_face_digest(core, tmp_path: Path):
    home = tmp_path / "home"
    sp = tmp_path / "spec.json"
    sf = tmp_path / "sample.md"
    cf = tmp_path / "cands.json"
    sp.write_text(json.dumps(_spec(), ensure_ascii=False), encoding="utf-8")
    sf.write_text(SAMPLE, encoding="utf-8")
    cf.write_text(json.dumps([
        {"kind": "recipe", "id": "rcp-long", "version": "1.2.0", "digest": "c" * 64,
         "form": "longform", "format": "md"},
        {"kind": "recipe", "id": "rcp-cards", "version": "1.0.0", "digest": "d" * 64,
         "form": "cards", "format": "md"},
    ]), encoding="utf-8")
    env = run_cli("order", "from-goal", "--root", str(home), "--sample", str(sf),
                  "--spec", str(sp), "--candidates", str(cf), "--out", str(tmp_path / "p.json"),
                  "--json").envelope()
    assert env["ok"], env
    p = env["result"]
    # core 直调同一 digest（CLI 与核心同一真相）
    direct = _proposal(core, candidates=json.loads(cf.read_text(encoding="utf-8")))
    assert p["proposal_digest"] == direct["proposal_digest"]
    assert len(p["candidate_paths"]) == 2
    # 未确认 → 建单被拒（q11 防错）
    no = run_cli("order", "from-proposal", str(tmp_path / "p.json"), "--root", str(home),
                 "--id", "po_acc-goal-3", "--at", AT, "--json").envelope()
    assert no["exit"] == 1 and no["error"]["code"] == "NF-GOAL-005"
    # 确认 + 选路径 → 建单 → draft，且 recipe 来自选中路径
    sel = run_cli("order", "proposal-edit", str(tmp_path / "p.json"), "--root", str(home),
                  "--confirm-all", "--select-path", "0", "--out", str(tmp_path / "pc.json"),
                  "--json").envelope()
    assert sel["ok"], sel
    built = run_cli("order", "from-proposal", str(tmp_path / "pc.json"), "--root", str(home),
                    "--id", "po_acc-goal-3", "--at", AT, "--json").envelope()
    assert built["ok"], built
    order = built["result"]["order"]
    assert order["state"] == "draft" and order["runs"] == [] and order["release_digest"] is None
    assert order["recipe"]["id"] == "rcp-long"
    assert built["result"]["proposal_digest"] == sel["result"]["proposal_digest"]
