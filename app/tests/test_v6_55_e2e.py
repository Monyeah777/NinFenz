"""V6-55 证据缺口提示（nf-evidence-gap-report/1 · link/list/operation）S1–S5 e2e。

覆盖 14 道：
1 schema/valid+invalid fixtures/registry/consent/docs/errors/Studio 静态；
2 无引用句→needs_evidence/no_source（gap path/offset/line/span/text 可定位）；
3 无来源数字→kind=number needs_evidence；纯标题/分隔线/围栏代码块不误报；
4 有效 [claim:id] / [claim:ledger/id]→source→claim→evidence 实链 supported；
5 未知引用 / 未核验 claim / 混合有效无效→invalid_evidence(claim_missing)；
6 claim evidence mismatch：evidence 缺失/被改、ledger 被改、claim.evidence_sha 不符→evidence_mismatch；
7 candidate accept 有 gaps→status=needs_evidence、target 不变、不写 acceptance、report 落盘可追；
8 无旁路/无自动接受：缺 confirm/reason 零写、ignore skip/force 参数、旧候选旧行为、[claim: 标记自动门、revise/discard/list 状态；
9 gap 一键跳转 fix_target（line/span/path/record_path/target_path/link_cmd/recheck_cmd）+ CLI 人类输出；
10 显式 link→重检：逐个补真实 verified claim 直到 all_supported；幂等；report digest 变化；
11 全部 supported→accept 通过应用 target、acceptance/item/回执带 evidence_gap 摘要；
12 伪造/未知/未核验 claim、缺 evidence/ledger 被改→NF-EG-030/031/032 零写；gap 不存在/无缺口/缺 confirm/空 reason；
13 show/list/tamper：被改报告/链接 NF-EG-040/023 进 invalid；按 candidate/object/status 过滤；stored submission 与 inline subject；跨 root 同 digest；
14 CLI 全流程（audit→accept 阻断 NF-EG-010→link→audit→accept 通过）、空文本、性能、权限矩阵、Studio 静态、回归旧 V6-46 语义。

运行：python -X utf8 -m pytest app/tests/test_v6_55_e2e.py -q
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
EGFIX = FIX / "evidence-gap"
AT = "2026-12-18T05:55:00+08:00"
AT2 = "2026-12-18T05:56:00+08:00"
AT3 = "2026-12-18T05:57:00+08:00"
TEXT = (EGFIX / "text_with_gaps.txt").read_text(encoding="utf-8")
TEXT_OK = (EGFIX / "text_all_supported.txt").read_text(encoding="utf-8")
FENCE = chr(96) * 3
NEW_SCHEMAS = ["nf-evidence-gap-report", "nf-evidence-gap-link", "nf-evidence-gap-list", "nf-evidence-gap-operation"]
READ_OPS = ["evidence-gap-audit", "evidence-gap-show", "evidence-gap-list"]
WRITE_OPS = ["evidence-gap-link"]
OPS = READ_OPS + WRITE_OPS
EG_CODES = [f"NF-EG-{i:03d}" for i in (1, 3, 4, 10, 11, 12, 13, 20, 21, 23, 30, 31, 32, 40, 60)]


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[(list(e.absolute_path), e.message) for e in errs][:5]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _dg(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _call(core: Path, op: str, req: dict) -> dict:
    p = subprocess.run([str(core), op, "--in", "-"], input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"), str(env.get("result"))[:600])
    return env["result"]


def _err(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and isinstance(env.get("error"), dict), (op, env)
    e = env["error"]
    assert e.get("code") and e.get("message") and e.get("fix"), (op, e)
    return env


def _fresh(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(EGFIX / "root", root)
    return root


def _origin() -> dict:
    return {"actor": "agent:v655", "provider": "acme", "model": {"provider": "acme", "name": "m55"}, "context_digest": "c" * 64}


def _submit(core: Path, root: Path, outputs=None, **over) -> dict:
    req = {"root": str(root), "target": "drafts/article.md", "outputs": outputs if outputs is not None else [{"text": TEXT}],
           "origin": _origin(), "at": AT, "by": "tester", "evidence_gap": True}
    req.update(over)
    return _ok(core, "candidate-submit", req)


def _accept(core: Path, root: Path, cid: str, **over) -> dict:
    req = {"root": str(root), "candidate_id": cid, "confirm": True, "reason": "v6-55 test accept", "at": AT2, "by": "tester"}
    req.update(over)
    return _call(core, "candidate-accept", req)


def _audit(core: Path, root: Path, **over) -> dict:
    req = {"root": str(root)}
    req.update(over)
    return _ok(core, "evidence-gap-audit", req)


def _link(core: Path, root: Path, cid: str, gap_id: str, claim_id: str, **over) -> dict:
    req = {"root": str(root), "candidate_id": cid, "gap_id": gap_id, "claim_id": claim_id, "confirm": True,
           "reason": "v6-55 补源", "at": AT2, "by": "tester"}
    req.update(over)
    return _ok(core, "evidence-gap-link", req)


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _cli_ok(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] == 0 and env["ok"] is True, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), env
    return env


# ---------------------------------------------------------------- 1

def test_01_schema_fixtures_registry_docs_errors_studio_static():
    stems = sorted(p.name[:-len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383, len(stems)
    for name in NEW_SCHEMAS:
        assert name in stems
        jsonschema.Draft202012Validator.check_schema(_schema(name))
        assert list((FIX / "schema" / "valid" / name).glob("*.json")), f"{name} 缺正样例"
        assert len(list((FIX / "schema" / "invalid" / name).glob("*.json"))) >= 2, f"{name} 反样例少于 2"
    exp = json.loads((FIX / "schema" / "invalid" / "EXPECTED.json").read_text(encoding="utf-8"))["fixtures"]
    for k, v in exp.items():
        if v["schema"] in NEW_SCHEMAS:
            assert all(c for c in v["codes"]), (k, v["codes"])
    ec = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = {c["code"]: c for c in ec["codes"]}
    for code in EG_CODES:
        assert code in codes, code
        c = codes[code]
        assert c["message"] and c["fix"] and c["exit"] in (1, 2, 3), c
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py"):
        p = subprocess.run(["python", "-X", "utf8", str(REPO / script), "--check"], cwd=str(REPO),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stdout + p.stderr
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    assert len(reg["entries"]) == 871
    for op in READ_OPS:
        e = by[op]
        assert e["annotations"]["readOnlyHint"] is True and e["annotations"]["idempotentHint"] is True, op
        assert e["consent_required"] is False and e["capability"] is None and e["side_effect"] == "none", op
    for op in WRITE_OPS:
        e = by[op]
        assert e["annotations"]["readOnlyHint"] is False and e["consent_required"] is True, op
        assert e["capability"] == "edit" and e["side_effect"] == "fs_write", op
        assert e["examples"] and any(x.get("output") for x in e["examples"]), f"{op} 缺实跑 golden"
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    for op in WRITE_OPS:
        assert caps.get(op) == "edit"
    tools = {o["name"]: o for o in json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]}
    for op in OPS:
        assert op in tools
    assert tools["evidence-gap-link"]["side_effect"] == "fs_write" and tools["evidence-gap-audit"]["side_effect"] == "none"
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtext = json.dumps(mcp, ensure_ascii=False)
    for op in OPS:
        assert op in mtext, op
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    for op in OPS:
        assert op in cli_doc, op
    assert "## 51. " in cli_doc and "nf evidence-gap" in cli_doc and "V6-55 证据缺口提示" in cli_doc
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "nf-evidence-gap-report/1" in contract and "5.65 V6-55 证据缺口提示" in contract
    # Studio 静态面（WinUI 构建 / UI smoke / 屏幕读屏器未跑，仅静态断言）
    win = REPO / "app" / "windows" / "src" / "NFStudio.App"
    svc = (win.parent / "NFStudio.App.Core" / "EvidenceGapService.cs").read_text(encoding="utf-8")
    xaml = (win / "Pages" / "EvidenceGapPage.xaml").read_text(encoding="utf-8")
    pcs = (win / "Pages" / "EvidenceGapPage.xaml.cs").read_text(encoding="utf-8")
    for token in ["evidence-gap-audit", "evidence-gap-show", "evidence-gap-list", "evidence-gap-link", "AuditCandidate", "LinkCandidate", "Show", "List"]:
        assert token in svc, token
    both = xaml + pcs
    for token in ["EvidenceGapPage", "CandidateIdBox", "SubmissionIdBox", "TextInputBox", "AuditButton", "AssertionsList",
                  "GapsList", "OnGapSelected", "JumpText", "GapStateText", "GapIdBox", "ClaimIdBox", "LedgerIdBox",
                  "ConfirmCheck", "LinkButton", "ReportIdBox", "ShowButton", "ListButton", "HelpButton", "ErrorText",
                  "FailureReasonText", "OnPageKeyDown", "AccessKey", "AutomationProperties.Name", "AutomationProperties.LiveSetting",
                  "needs_evidence", "supported", "confirmed", "待证", "一键跳转"]:
        assert token in both, token
    for token in ["OnGapSelected", "OnAudit", "OnLink", "OnShow", "OnList", "OnHelp", "VirtualKey.Escape", "VirtualKey.Enter", "fix_target", "link_cmd", "recheck_cmd"]:
        assert token in pcs, token
    mw = (win / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    apps = (win / "AppServices.cs").read_text(encoding="utf-8")
    assert 'x:Name="EvidenceGapNav"' in mw and "OnEvidenceGap" in mwcs and "EvidenceGapPage" in mwcs
    assert "EvidenceGapService" in apps and "EvidenceGap" in apps


# ---------------------------------------------------------------- 2

def test_02_no_citation_assertion_gap_locatable(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    r = _audit(core, root, text="没有任何引用的一句话。")
    _js("nf-evidence-gap-report", r)
    assert r["schema"] == "nf-evidence-gap-report/1" and r["id"].startswith("egr_")
    assert r["report_digest"] == _dg({k: r[k] for k in ("schema", "subject", "assertions", "gaps", "summary")})
    assert r["subject"]["kind"] == "submission" and r["subject"]["id"] == "inline" and r["subject"]["path"] == "inline"
    assert r["status"] == "needs_evidence" and r["ok"] is False and r["fix"]
    a = r["assertions"][0]
    assert a["state"] == "needs_evidence" and a["reason"] == "no_source" and a["kind"] == "assertion"
    assert a["text"] == "没有任何引用的一句话。" and a["citations"] == [] and a["claim_refs"] == []
    assert a["path"] == "$.output.text" and a["gap_id"] == "gap_1" and a["span"] == {"start": 0, "end": 11, "line": 1}
    g = r["gaps"][0]
    assert g["id"] == "gap_1" and g["assertion_id"] == "as_1" and g["reason"] == "no_source"
    assert g["path"] == "$.output.text" and g["offset"] == 0 and g["end_offset"] == 11 and g["line"] == 1
    assert g["text"] == "没有任何引用的一句话。" and g["fix"]
    assert r["summary"] == {"total": 1, "supported": 0, "needs_evidence": 1, "invalid_evidence": 0, "gaps": 1}
    r2 = _audit(core, root, text="没有任何引用的一句话。")
    assert r2["report_digest"] == r["report_digest"] and r2["id"] == r["id"]
    root2 = _fresh(tmp_path, "root2")
    assert _audit(core, root2, text="没有任何引用的一句话。")["report_digest"] == r["report_digest"]
    cid = _submit(core, root)["candidate_ids"][0]
    rep = _audit(core, root, candidate_id=cid)
    assert rep["subject"]["kind"] == "candidate" and rep["subject"]["id"] == cid and rep["subject"]["target_path"] == "drafts/article.md"
    assert rep["summary"] == {"total": 5, "supported": 1, "needs_evidence": 2, "invalid_evidence": 2, "gaps": 4}, rep["summary"]
    states = [(a["kind"], a["state"], a["reason"]) for a in rep["assertions"]]
    assert states == [("number", "supported", None), ("assertion", "needs_evidence", "no_source"),
                      ("number", "invalid_evidence", "claim_missing"), ("assertion", "invalid_evidence", "claim_missing"),
                      ("number", "needs_evidence", "no_source")], states
    for a in rep["assertions"]:
        sp = a["span"]
        assert TEXT[sp["start"]:sp["end"]] == a["text"], a
        assert TEXT[:sp["start"]].count("\n") + 1 == a["line"] == sp["line"], a
    for g in rep["gaps"]:
        assert TEXT[g["offset"]:g["end_offset"]] == g["text"] and g["line"] == TEXT[:g["offset"]].count("\n") + 1


# ---------------------------------------------------------------- 3

def test_03_number_without_source_and_no_false_positive(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    text = "# 只有标题没有断言\n\n成本下降 32%。\n没有数字的断言。\n---\n\n" + FENCE + "\n100 200\n" + FENCE + "\n|---|---|\n"
    r = _audit(core, root, text=text)
    assert r["summary"]["total"] == 2, [(a["kind"], a["text"]) for a in r["assertions"]]
    assert [a["kind"] for a in r["assertions"]] == ["number", "assertion"]
    assert all(a["state"] == "needs_evidence" and a["reason"] == "no_source" for a in r["assertions"])
    assert [g["id"] for g in r["gaps"]] == ["gap_1", "gap_2"]
    assert all("#" not in a["text"] and "100" not in a["text"] and "---" not in a["text"] for a in r["assertions"])
    ok = _audit(core, root, text="成本下降 32% [claim:claim-cost]。\n# 标题\n\n" + FENCE + "\n99%\n" + FENCE + "\n")
    assert ok["summary"] == {"total": 1, "supported": 1, "needs_evidence": 0, "invalid_evidence": 0, "gaps": 0}
    assert ok["assertions"][0]["kind"] == "number" and ok["status"] == "all_supported" and ok["ok"] is True


# ---------------------------------------------------------------- 4

def test_04_valid_citation_supported_full_chain(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    r = _audit(core, root, text="成本下降 32% [claim:claim-cost]。\n延迟下降 18% [claim:claims-main/claim-latency]。")
    assert r["status"] == "all_supported" and r["ok"] is True and r["gaps"] == []
    for a in r["assertions"]:
        assert a["state"] == "supported" and a["reason"] is None and a["gap_id"] is None
        assert len(a["claim_refs"]) == 1 and a["claim_refs"][0]["valid"] is True
        cr = a["claim_refs"][0]
        assert cr["via"] == "citation" and cr["claim_status"] == "verified" and cr["source"] == "bench:cost-2026"
        ledger = json.loads((root / cr["ledger_path"]).read_text(encoding="utf-8"))
        assert cr["ledger_sha256"] == _dg({k: v for k, v in ledger.items() if k not in ("ledger_sha256", "signature")})
        ev = root / "claim-evidence" / f"{cr['evidence_sha256']}.json"
        assert ev.is_file() and hashlib.sha256(ev.read_bytes()).hexdigest() == cr["evidence_sha256"]
    assert [c["claim_id"] for c in r["assertions"][0]["claim_refs"]] == ["claim-cost"]
    assert [c["claim_id"] for c in r["assertions"][1]["claim_refs"]] == ["claim-latency"]
    m = _audit(core, root, text="两个来源都支持 [claim:claim-cost] [claim:claim-latency]。")
    assert m["assertions"][0]["state"] == "supported" and len(m["assertions"][0]["claim_refs"]) == 2
    assert m["assertions"][0]["citations"] == ["claim-cost", "claim-latency"]


# ---------------------------------------------------------------- 5

def test_05_unknown_and_unverified_citation_invalid(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    r = _audit(core, root, text="增长 5 倍 [claim:ghost]。\n未核验句 [claim:claims-main/claim-unverified]。\n混合 [claim:claim-cost] [claim:ghost]。")
    assert len(r["assertions"]) == 3
    for a in r["assertions"]:
        assert a["state"] == "invalid_evidence" and a["reason"] == "claim_missing", a
        assert a["gap_id"] is not None
    assert r["status"] == "invalid_evidence" and r["ok"] is False
    assert [g["reason"] for g in r["gaps"]] == ["claim_missing", "claim_missing", "claim_missing"]
    unv = r["assertions"][1]["claim_refs"][0]
    assert unv["valid"] is False and unv["claim_status"] == "unverified" and "verified" in unv["error"]
    ghost = r["assertions"][0]["claim_refs"][0]
    assert ghost["valid"] is False and ghost["claim_id"] == "ghost" and ghost["ledger_id"] == ""
    mixed = r["assertions"][2]["claim_refs"]
    assert [x["valid"] for x in mixed] == [True, False]
    l = _audit(core, root, text="未知 ledger [claim:no-such-ledger/claim-cost]。")
    assert l["assertions"][0]["state"] == "invalid_evidence" and l["gaps"][0]["reason"] == "claim_missing"


# ---------------------------------------------------------------- 6

def test_06_claim_evidence_mismatch_tamper(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    ev_dir = root / "claim-evidence"
    ev_file = next(ev_dir.glob("*.json"))
    orig_ev = ev_file.read_bytes()
    ev_file.write_bytes(orig_ev + b" ")
    r = _audit(core, root, text="成本下降 32% [claim:claim-cost]。")
    assert r["assertions"][0]["state"] == "invalid_evidence" and r["gaps"][0]["reason"] == "evidence_mismatch"
    assert r["assertions"][0]["claim_refs"][0]["reason"] == "evidence_mismatch"
    ev_file.write_bytes(orig_ev)
    ev_file.unlink()
    r = _audit(core, root, text="成本下降 32% [claim:claim-cost]。")
    assert r["assertions"][0]["state"] == "invalid_evidence" and r["gaps"][0]["reason"] == "evidence_mismatch"
    assert "缺失" in r["assertions"][0]["claim_refs"][0]["error"]
    ev_file.write_bytes(orig_ev)
    lp = root / "claim-ledgers" / "claims-main.json"
    orig_ledger = lp.read_text(encoding="utf-8")
    led = json.loads(orig_ledger)
    led["claims"][0]["statement"] = "被改的声明"
    lp.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    r = _audit(core, root, text="成本下降 32% [claim:claim-cost]。")
    assert r["assertions"][0]["state"] == "invalid_evidence" and r["gaps"][0]["reason"] == "evidence_mismatch"
    led["claims"][0]["evidence_sha256"] = "0" * 64
    led["ledger_sha256"] = _dg({k: v for k, v in led.items() if k not in ("ledger_sha256", "signature")})
    lp.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    r = _audit(core, root, text="成本下降 32% [claim:claim-cost]。")
    assert r["assertions"][0]["state"] == "invalid_evidence" and r["gaps"][0]["reason"] == "evidence_mismatch"
    lp.write_text(orig_ledger, encoding="utf-8")
    assert _audit(core, root, text="成本下降 32% [claim:claim-cost]。")["status"] == "all_supported"


# ---------------------------------------------------------------- 7

def test_07_accept_blocked_on_gaps_target_unchanged_report_traceable(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    target = root / "drafts" / "article.md"
    before_target = target.read_bytes()
    cid = _submit(core, root)["candidate_ids"][0]
    rep = _audit(core, root, candidate_id=cid)
    env = _call(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "confirm": True, "reason": "must block", "at": AT2, "by": "tester"})
    assert env["exit"] == 1 and env["ok"] is False
    rc = env["result"]
    _js("nf-candidate-operation", rc)
    assert rc["action"] == "accept" and rc["status"] == "needs_evidence" and rc["ok"] is False
    assert rc["applied"] is False and rc["changed"] is True and rc["already"] is False
    assert rc.get("acceptance_id") is None and rc["gap_report"]["report_digest"] == rep["report_digest"]
    assert rc["gap_report"]["id"] == rep["id"] and rc["evidence_gap"]["report_id"] == rep["id"]
    assert rc["fix"] and any(i["code"] == "NF-EG-010" for i in rc["issues"])
    assert len(rc["issues"]) == 4 and all(i["severity"] == "error" and i["path"] == "$.output.text" and i["fix"] for i in rc["issues"])
    assert target.read_bytes() == before_target
    assert not (root / "candidates" / "acceptances").exists() or not list((root / "candidates" / "acceptances").glob("*.json"))
    sh = _ok(core, "candidate-show", {"root": str(root), "candidate_id": cid})
    _js("nf-candidate-show", sh)
    assert sh["status"] == "needs_evidence" and sh["candidate"]["status"] == "needs_evidence"
    assert sh["candidate"]["evidence_gap"]["report_id"] == rep["id"]
    rp = root / "evidence-gap-reports" / f"{rep['id']}.json"
    assert rp.is_file()
    shown = _ok(core, "evidence-gap-show", {"root": str(root), "report_id": rep["id"]})
    assert shown["report_digest"] == rep["report_digest"] and shown["summary"]["gaps"] == 4
    lst = _ok(core, "evidence-gap-list", {"root": str(root), "candidate_id": cid})
    _js("nf-evidence-gap-list", lst)
    assert lst["count"] == 1 and lst["reports"][0]["report_id"] == rep["id"] and lst["reports"][0]["status"] == "invalid_evidence"
    assert lst["reports"][0]["gap_count"] == 4 and lst["invalid"] == []
    ver = _ok(core, "candidate-verify", {"root": str(root), "batch_id": sh["batch_id"]})
    assert ver["ok"] is True, ver
    cl = _ok(core, "candidate-list", {"root": str(root)})
    b = [x for x in cl["batches"] if x["batch_id"] == sh["batch_id"]][0]
    assert b["counts"]["needs_evidence"] == 1 and b["status"] == "open"
    env2 = _call(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "confirm": True, "reason": "retry", "at": AT3, "by": "tester"})
    assert env2["exit"] == 1 and env2["result"]["status"] == "needs_evidence"
    assert target.read_bytes() == before_target
    assert not (root / "candidates" / "acceptances").exists() or not list((root / "candidates" / "acceptances").glob("*.json"))


# ---------------------------------------------------------------- 8

def test_08_no_bypass_and_old_behaviour(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    cid = _submit(core, root)["candidate_ids"][0]
    e = _err(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "reason": "no confirm"})
    assert e["error"]["code"] == "NF-CAND-030"
    e = _err(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "confirm": True, "reason": "  "})
    assert e["error"]["code"] == "NF-CAND-031"
    for over in ({"skip_evidence_gap": True}, {"force": True}, {"evidence_gap": False}, {"allow_ungrounded": True}):
        req = {"root": str(root), "candidate_id": cid, "confirm": True, "reason": "bypass?", "at": AT2}
        req.update(over)
        env = _call(core, "candidate-accept", req)
        assert env["exit"] == 1 and env["result"]["status"] == "needs_evidence", (over, env.get("error"))
    e = _err(core, "candidate-submit", {"root": str(root), "target": "drafts/article.md", "outputs": [{"text": TEXT}], "origin": _origin(), "at": AT})
    assert e["error"]["code"] == "NF-CAND-010"
    root_old = _fresh(tmp_path, "root_old")
    old = _submit(core, root_old, outputs=[{"text": "一段旧式候选正文，没有引用标记。"}], evidence_gap=False)
    assert old["batch"].get("evidence_gap") is None
    old_cid = old["candidate_ids"][0]
    env = _accept(core, root_old, old_cid)
    assert env["exit"] == 0 and env["result"]["status"] == "accepted"
    root_m = _fresh(tmp_path, "root_marker")
    mk = _submit(core, root_m, outputs=[{"text": "增长 5 倍 [claim:claim-ghost]。"}], evidence_gap=False)
    assert mk["batch"].get("evidence_gap") is None
    env = _accept(core, root_m, mk["candidate_ids"][0])
    assert env["exit"] == 1 and env["result"]["status"] == "needs_evidence"
    root_r = _fresh(tmp_path, "root_rev")
    rcid = _submit(core, root_r)["candidate_ids"][0]
    env = _accept(core, root_r, rcid)
    assert env["exit"] == 1 and env["result"]["status"] == "needs_evidence"
    rev = _ok(core, "candidate-revise", {"root": str(root_r), "candidate_id": rcid, "output": {"text": TEXT_OK}, "reason": "改用有来源文本", "at": AT3, "by": "tester"})
    assert rev["status"] == "pending" and "evidence_gap" not in rev["candidate"]
    env = _accept(core, root_r, rcid)
    assert env["exit"] == 0 and env["result"]["status"] == "accepted"
    assert (root_r / "drafts" / "article.md").read_text(encoding="utf-8") == TEXT_OK
    root_d = _fresh(tmp_path, "root_dis")
    dcid = _submit(core, root_d)["candidate_ids"][0]
    assert _accept(core, root_d, dcid)["exit"] == 1
    dis = _ok(core, "candidate-discard", {"root": str(root_d), "batch_id": _ok(core, "candidate-show", {"root": str(root_d), "candidate_id": dcid})["batch_id"], "reason": "丢弃待证候选", "at": AT3})
    assert dcid in dis["discarded_ids"]


# ---------------------------------------------------------------- 9

def test_09_gap_fix_target_jump_and_cli_human(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    cid = _submit(core, root)["candidate_ids"][0]
    rep = _audit(core, root, candidate_id=cid)
    batch_id = _ok(core, "candidate-show", {"root": str(root), "candidate_id": cid})["batch_id"]
    rec_path = f"candidates/batches/{batch_id}.json"
    for g in rep["gaps"]:
        t = g["fix_target"]
        assert t["kind"] == "evidence-gap-link" and t["line"] == g["line"] and t["offset"] == g["offset"]
        assert t["span"] == {"start": g["offset"], "end": g["end_offset"], "line": g["line"]}
        assert t["text_path"] == "$.output.text" and t["target_path"] == "drafts/article.md" and t["record_path"] == rec_path
        assert t["claim_ledgers_dir"] == "claim-ledgers" and t["evidence_dir"] == "claim-evidence"
        assert ("--gap-id " + g["id"]) in t["link_cmd"] and "evidence-gap link" in t["link_cmd"] and "--confirm" in t["link_cmd"]
        assert "evidence-gap audit" in t["recheck_cmd"] and cid in t["recheck_cmd"]
    g2 = [g for g in rep["gaps"] if g["id"] == "gap_2"][0]
    assert TEXT[g2["fix_target"]["offset"]:g2["fix_target"]["span"]["end"]] == g2["text"] == "没有来源的一句话。"
    env = run_cli("--json", "evidence-gap", "audit", "--root", str(root), "--candidate-id", cid).envelope()
    assert env["exit"] == 0 and env["ok"] is True
    assert env["result"]["report_digest"] == rep["report_digest"]
    hum = run_cli("evidence-gap", "audit", "--root", str(root), "--candidate-id", cid)
    assert hum.returncode == 0 and "[GAP] gap_2" in hum.stdout
    assert "jump:" in hum.stdout
    assert "evidence-gap link --root <root> --candidate-id " + cid + " --gap-id gap_2" in hum.stdout
    assert "recheck: nf evidence-gap audit --root <root> --candidate-id " + cid in hum.stdout
    inline = _cli_ok("evidence-gap", "audit", "--root", str(root), "--text", "没有来源的一句 42。")
    assert inline["summary"]["total"] == 1 and inline["assertions"][0]["kind"] == "number" and inline["gaps"][0]["reason"] == "no_source"


# ---------------------------------------------------------------- 10

def test_10_link_recheck_all_supported(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    cid = _submit(core, root)["candidate_ids"][0]
    rep0 = _audit(core, root, candidate_id=cid)
    assert rep0["summary"]["gaps"] == 4
    l1 = _link(core, root, cid, "gap_2", "claim-latency")
    _js("nf-evidence-gap-operation", l1)
    assert l1["action"] == "link" and l1["ok"] is True and l1["already"] is False and l1["changed"] is True and l1["confirm"] is True
    assert l1["status"] == "invalid_evidence" and l1["gap_count"] == 3 and l1["report"]["summary"]["total"] == 5
    assert l1["report"]["summary"]["supported"] == 2 and l1["report"]["summary"]["needs_evidence"] == 1 and l1["report"]["summary"]["invalid_evidence"] == 2
    assert l1["report_digest"] == l1["report"]["report_digest"] and l1["report_digest"] != rep0["report_digest"]
    assert l1["receipt_digest"] == _dg({k: v for k, v in l1.items() if k != "receipt_digest"})
    a2 = [a for a in l1["report"]["assertions"] if a["id"] == "as_2"][0]
    assert a2["state"] == "supported" and a2["claim_refs"][0]["via"] == "link" and a2["claim_refs"][0]["valid"] is True
    assert a2["claim_refs"][0]["claim_id"] == "claim-latency" and not a2["citations"]
    link_files = list((root / "evidence-gap-links").glob("*.json"))
    assert len(link_files) == 1
    ldoc = json.loads(link_files[0].read_text(encoding="utf-8"))
    _js("nf-evidence-gap-link", ldoc)
    assert ldoc["link_id"] == l1["link_id"] and ldoc["link_digest"] == l1["link_digest"]
    assert ldoc["link_digest"] == _dg({k: ldoc[k] for k in ("schema", "subject", "links")})
    assert ldoc["links"][0]["gap_id"] == "gap_2" and ldoc["links"][0]["assertion_id"] == "as_2"
    assert ldoc["links"][0]["ledger_sha256"] == a2["claim_refs"][0]["ledger_sha256"] and ldoc["links"][0]["evidence_sha256"] == a2["claim_refs"][0]["evidence_sha256"]
    d = _link(core, root, cid, "gap_2", "claim-latency", at=AT3)
    assert d["already"] is True and d["changed"] is False and d["claim_ref"]["valid"] is True
    assert len(json.loads(link_files[0].read_text(encoding="utf-8"))["links"]) == 1
    # accept 仍被阻断一次（把 link 后 report 落盘可追）
    mid = _accept(core, root, cid)
    assert mid["exit"] == 1 and mid["result"]["status"] == "needs_evidence"
    assert mid["result"]["gap_report"]["report_digest"] == l1["report_digest"]
    l2 = _link(core, root, cid, "gap_3", "claim-latency", ledger_id="claims-main")
    assert l2["status"] == "invalid_evidence" and l2["gap_count"] == 2
    l3 = _link(core, root, cid, "gap_4", "claim-cost", ledger_id="claims-main")
    assert l3["gap_count"] == 1
    l4 = _link(core, root, cid, "gap_5", "claim-cost")
    assert l4["status"] == "all_supported" and l4["gap_count"] == 0 and l4["report"]["ok"] is True and l4["report"]["gaps"] == []
    assert l4["report"]["summary"] == {"total": 5, "supported": 5, "needs_evidence": 0, "invalid_evidence": 0, "gaps": 0}
    assert l4["link_count"] == 4 and l4["added"] == 1
    rep4 = _audit(core, root, candidate_id=cid)
    assert rep4["status"] == "all_supported" and rep4["ok"] is True and rep4["gaps"] == []
    assert rep4["report_digest"] == l4["report_digest"]
    e = _err(core, "evidence-gap-link", {"root": str(root), "candidate_id": cid, "gap_id": "gap_1", "claim_id": "claim-cost", "confirm": True, "reason": "no gap"})
    assert e["error"]["code"] == "NF-EG-021"
    accenv = _accept(core, root, cid)
    assert accenv["exit"] == 0 and accenv["result"]["status"] == "accepted"
    lst = _ok(core, "evidence-gap-list", {"root": str(root), "candidate_id": cid})
    assert len(lst["links"]) == 1 and lst["links"][0]["link_count"] == 4 and len(lst["reports"]) == 2
    assert {r["status"] for r in lst["reports"]} == {"invalid_evidence", "all_supported"}
    assert lst["links"][0]["link_id"] == l4["link_id"]


# ---------------------------------------------------------------- 11

def test_11_all_supported_accept_passes(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    target = root / "drafts" / "article.md"
    cid = _submit(core, root, outputs=[{"text": TEXT_OK}])["candidate_ids"][0]
    rep = _audit(core, root, candidate_id=cid)
    assert rep["status"] == "all_supported" and rep["summary"] == {"total": 2, "supported": 2, "needs_evidence": 0, "invalid_evidence": 0, "gaps": 0}
    env = _call(core, "candidate-accept", {"root": str(root), "candidate_id": cid, "confirm": True, "reason": "all supported", "at": AT2, "by": "tester"})
    assert env["exit"] == 0 and env["ok"] is True, env.get("error")
    rc = env["result"]
    _js("nf-candidate-operation", rc)
    assert rc["status"] == "accepted" and rc["applied"] is True and rc["evidence_gap"]["report_id"] == rep["id"]
    assert rc["evidence_gap"]["report_digest"] == rep["report_digest"]
    assert target.read_text(encoding="utf-8") == TEXT_OK
    acc = json.loads((root / "candidates" / "acceptances" / f"{cid}.json").read_text(encoding="utf-8"))
    _js("nf-candidate-acceptance", acc)
    assert acc["evidence_gap"]["report_id"] == rep["id"] and acc["applied_digest"] == hashlib.sha256(TEXT_OK.encode("utf-8")).hexdigest()
    sh = _ok(core, "candidate-show", {"root": str(root), "candidate_id": cid})
    assert sh["status"] == "accepted" and sh["candidate"]["evidence_gap"]["report_id"] == rep["id"]
    assert sh["acceptance"]["evidence_gap"]["report_digest"] == rep["report_digest"]
    rep_file = root / "evidence-gap-reports" / f"{rep['id']}.json"
    assert rep_file.is_file()
    assert _ok(core, "evidence-gap-show", {"root": str(root), "report_id": rep["id"]})["report_digest"] == rep["report_digest"]
    lst = _ok(core, "evidence-gap-list", {"root": str(root), "status": "all_supported"})
    assert lst["count"] == 1 and lst["reports"][0]["report_id"] == rep["id"] and lst["reports"][0]["ok"] is True
    assert _ok(core, "candidate-verify", {"root": str(root), "candidate_id": cid})["ok"] is True


# ---------------------------------------------------------------- 12

def test_12_forged_or_invalid_claim_rejected_zero_write(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    cid = _submit(core, root)["candidate_ids"][0]
    before = _tree(root)
    base = {"root": str(root), "candidate_id": cid, "gap_id": "gap_2", "confirm": True, "reason": "forge", "at": AT2}
    e = _err(core, "evidence-gap-link", {**base, "claim_id": "claim-not-exist"})
    assert e["error"]["code"] == "NF-EG-030"
    e = _err(core, "evidence-gap-link", {**base, "claim_id": "claim-cost", "ledger_id": "no-such-ledger"})
    assert e["error"]["code"] == "NF-EG-030"
    e = _err(core, "evidence-gap-link", {**base, "claim_id": "claim-unverified"})
    assert e["error"]["code"] == "NF-EG-031"
    ev_file = next((root / "claim-evidence").glob("*.json"))
    orig_ev = ev_file.read_bytes()
    ev_file.write_bytes(orig_ev + b"x")
    e = _err(core, "evidence-gap-link", {**base, "claim_id": "claim-cost"})
    assert e["error"]["code"] == "NF-EG-032"
    ev_file.unlink()
    e = _err(core, "evidence-gap-link", {**base, "claim_id": "claim-cost"})
    assert e["error"]["code"] == "NF-EG-032"
    ev_file.write_bytes(orig_ev)
    lp = root / "claim-ledgers" / "claims-main.json"
    orig_ledger = lp.read_text(encoding="utf-8")
    led = json.loads(orig_ledger); led["claims"][0]["statement"] = "tampered"; lp.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    e = _err(core, "evidence-gap-link", {**base, "claim_id": "claim-cost"})
    assert e["error"]["code"] == "NF-EG-032"
    lp.write_text(orig_ledger, encoding="utf-8")
    e = _err(core, "evidence-gap-link", {**base, "gap_id": "gap_99", "claim_id": "claim-cost"})
    assert e["error"]["code"] == "NF-EG-020"
    e = _err(core, "evidence-gap-link", {"root": str(root), "candidate_id": cid, "gap_id": "gap_2", "claim_id": "claim-cost", "reason": "x"})
    assert e["error"]["code"] == "NF-EG-012" and e["exit"] == 3
    e = _err(core, "evidence-gap-link", {**base, "reason": "   ", "claim_id": "claim-cost"})
    assert e["error"]["code"] == "NF-EG-013" and e["exit"] == 3
    assert _tree(root) == before
    assert not (root / "evidence-gap-links").exists()
    ok = _link(core, root, cid, "gap_2", "claim-cost")
    lf = next((root / "evidence-gap-links").glob("*.json"))
    orig_link = lf.read_text(encoding="utf-8")
    bad = json.loads(orig_link); bad["links"][0]["claim_id"] = "claim-latency"; bad["links"][0]["ledger_sha256"] = "0" * 64
    lf.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    e = _err(core, "evidence-gap-audit", {"root": str(root), "candidate_id": cid})
    assert e["error"]["code"] == "NF-EG-023"
    lst = _ok(core, "evidence-gap-list", {"root": str(root)})
    assert len(lst["invalid"]) == 1 and lst["invalid"][0]["code"] == "NF-EG-023"
    lf.write_text(orig_link, encoding="utf-8")
    assert _audit(core, root, candidate_id=cid)["report_digest"] == ok["report_digest"]


# ---------------------------------------------------------------- 13

def test_13_show_list_tamper_filters_and_subjects(core: Path, tmp_path: Path):
    root = _fresh(tmp_path)
    cid = _submit(core, root)["candidate_ids"][0]
    rep = _audit(core, root, candidate_id=cid)
    rp = root / "evidence-gap-reports" / f"{rep['id']}.json"
    rp.parent.mkdir(exist_ok=True)
    rp.write_text(json.dumps(rep, ensure_ascii=False), encoding="utf-8")
    orig = rp.read_text(encoding="utf-8")
    bad = json.loads(orig); bad["summary"]["gaps"] = 0; rp.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    e = _err(core, "evidence-gap-show", {"root": str(root), "report_id": rep["id"]})
    assert e["error"]["code"] == "NF-EG-040"
    lst = _ok(core, "evidence-gap-list", {"root": str(root)})
    assert lst["count"] == 0 and len(lst["invalid"]) == 1 and lst["invalid"][0]["code"] == "NF-EG-040"
    _js("nf-evidence-gap-list", lst)
    rp.write_text(orig, encoding="utf-8")
    assert _ok(core, "evidence-gap-show", {"root": str(root), "report_id": rep["id"]})["id"] == rep["id"]
    e = _err(core, "evidence-gap-show", {"root": str(root), "report_id": "egr_" + "0" * 16})
    assert e["error"]["code"] == "NF-EG-004"
    e = _err(core, "evidence-gap-show", {"root": str(root), "report_id": "bad-id"})
    assert e["error"]["code"] == "NF-EG-001"
    renamed = root / "evidence-gap-reports" / ("egr_" + "f" * 16 + ".json")
    rp.rename(renamed)
    lst = _ok(core, "evidence-gap-list", {"root": str(root)})
    assert len(lst["invalid"]) == 1 and lst["invalid"][0]["code"] == "NF-EG-040"
    renamed.rename(rp)
    _link(core, root, cid, "gap_2", "claim-latency")
    assert _ok(core, "evidence-gap-list", {"root": str(root), "candidate_id": cid})["count"] == 2
    assert _ok(core, "evidence-gap-list", {"root": str(root), "candidate_id": "cd_" + "0" * 16})["count"] == 0
    assert _ok(core, "evidence-gap-list", {"root": str(root), "status": "all_supported"})["count"] == 0
    assert _ok(core, "evidence-gap-list", {"root": str(root), "subject_kind": "candidate", "subject_id": cid})["count"] == 2
    assert _ok(core, "evidence-gap-list", {"root": str(root), "subject_kind": "submission"})["count"] == 0
    io = _audit(core, root, output={"text": "内联输出里没有来源的数字 7%。"})
    assert io["subject"]["kind"] == "submission" and io["subject"]["id"] == "inline" and io["assertions"][0]["state"] == "needs_evidence"
    root2 = _fresh(tmp_path, "root_b")
    assert _audit(core, root2, output={"text": "内联输出里没有来源的数字 7%。"})["report_digest"] == io["report_digest"]
    sub_id = "sub_0123456789abcdef"
    out = {"text": "提交里未注来源的论断 88%。"}
    rec = {"schema": "nf-slot-task-submission/1", "id": sub_id, "task_id": "st_0123456789abcdef", "task_digest": "a" * 64,
           "output": out, "output_digest": _dg(out), "status": "accepted", "issues": [],
           "checks": [{"id": "c1", "kind": "schema", "verdict": "pass", "path": "$", "message": "ok"}], "submission_digest": "b" * 64}
    (root / "slot-task-submissions").mkdir(exist_ok=True)
    (root / "slot-task-submissions" / f"{sub_id}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    sr = _audit(core, root, submission_id=sub_id)
    assert sr["subject"]["kind"] == "submission" and sr["subject"]["id"] == sub_id and sr["subject"]["path"] == f"slot-task-submissions/{sub_id}.json"
    assert sr["summary"]["total"] == 1 and sr["gaps"][0]["reason"] == "no_source"
    rec2 = dict(rec); rec2["output"] = {"text": "changed"}; (root / "slot-task-submissions" / f"{sub_id}.json").write_text(json.dumps(rec2, ensure_ascii=False), encoding="utf-8")
    e = _err(core, "evidence-gap-audit", {"root": str(root), "submission_id": sub_id})
    assert e["error"]["code"] == "NF-EG-003"
    e = _err(core, "evidence-gap-audit", {"root": str(root)})
    assert e["error"]["code"] == "NF-EG-001"
    e = _err(core, "evidence-gap-audit", {"root": str(root), "candidate_id": cid, "text": "x"})
    assert e["error"]["code"] == "NF-EG-001"


# ---------------------------------------------------------------- 14

def test_14_cli_full_flow_empty_text_perf_permissions_regression(core: Path, tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh(tmp_path)
    out_file = tmp_path / "cand.json"
    out_file.write_text(json.dumps({"text": TEXT}, ensure_ascii=False), encoding="utf-8")
    sub = _cli_ok("candidate", "submit", "drafts/article.md", str(out_file), "--root", str(root), "--actor", "agent:v655",
                  "--context-digest", "c" * 64, "--evidence-gap", "--by", "tester", "--at", AT)
    cid = sub["candidate_ids"][0]
    aud = _cli_ok("evidence-gap", "audit", "--root", str(root), "--candidate-id", cid)
    assert aud["summary"]["gaps"] == 4
    target_before = (root / "drafts" / "article.md").read_bytes()
    env = _cli_err("candidate", "accept", "--root", str(root), cid, "--confirm", "--reason", "try", "--at", AT2, "--by", "tester")
    assert env["exit"] == 1 and env["error"]["code"] == "NF-EG-010"
    assert env["result"]["status"] == "needs_evidence" and "4 处缺口" in env["error"]["message"]
    assert (root / "drafts" / "article.md").read_bytes() == target_before
    e = _cli_err("evidence-gap", "link", "--root", str(root), "--candidate-id", cid, "--gap-id", "gap_2", "--claim-id", "claim-latency", "--reason", "x")
    assert e["error"]["code"] == "NF-EG-012"
    e = _cli_err("evidence-gap", "link", "--root", str(root), "--candidate-id", cid, "--gap-id", "gap_2", "--claim-id", "claim-nope", "--confirm", "--reason", "x")
    assert e["error"]["code"] == "NF-EG-030"
    for gid, claim in (("gap_2", "claim-latency"), ("gap_3", "claim-latency"), ("gap_4", "claim-cost"), ("gap_5", "claim-cost")):
        lk = _cli_ok("evidence-gap", "link", "--root", str(root), "--candidate-id", cid, "--gap-id", gid, "--claim-id", claim, "--confirm", "--reason", "cli 补源", "--at", AT2)
        assert lk["schema"] == "nf-evidence-gap-operation/1"
    assert lk["status"] == "all_supported" and lk["gap_count"] == 0
    aud2 = _cli_ok("evidence-gap", "audit", "--root", str(root), "--candidate-id", cid)
    assert aud2["report_digest"] == lk["report_digest"] and aud2["status"] == "all_supported"
    lst = _cli_ok("evidence-gap", "list", "--root", str(root), "--candidate-id", cid)
    assert lst["count"] >= 2 and lst["invalid"] == []
    acc = _cli_ok("candidate", "accept", "--root", str(root), cid, "--confirm", "--reason", "all supported", "--at", AT3, "--by", "tester")
    assert acc["status"] == "accepted" and acc["applied"] is True
    assert (root / "drafts" / "article.md").read_text(encoding="utf-8") == TEXT
    shown = _cli_ok("evidence-gap", "show", "--root", str(root), "--report-id", aud2["id"])
    assert shown["report_digest"] == aud2["report_digest"] and shown["status"] == "all_supported"
    empty = _audit(core, root, text="")
    assert empty["assertions"] == [] and empty["gaps"] == [] and empty["summary"]["total"] == 0 and empty["status"] == "all_supported" and empty["ok"] is True
    big = "".join(f"第{i}行结论：指标提升 {i}%。\n" for i in range(1, 201))
    times = []
    for _ in range(5):
        t0 = time.perf_counter(); r = _audit(core, root, text=big); times.append(time.perf_counter() - t0)
    times.sort(); p95 = times[-1]
    assert r["summary"]["total"] == 200 and r["summary"]["gaps"] == 200 and r["summary"]["needs_evidence"] == 200
    perf_results.append(perf_gate.check_samples("v6_55_e2e.p95.p95", budget_ms=2000.0, metric="p95", samples_ms=[(p95) * 1000.0], environment=_perf_env))
    reg = {e["name"]: e for e in json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))["entries"]}
    assert reg["evidence-gap-link"]["consent_required"] is True and reg["evidence-gap-link"]["capability"] == "edit"
    assert reg["evidence-gap-audit"]["consent_required"] is False and reg["evidence-gap-audit"]["capability"] is None
    root_old = _fresh(tmp_path, "root_old14")
    old = _ok(core, "candidate-submit", {"root": str(root_old), "target": "drafts/article.md", "outputs": [{"text": "普通旧候选，没有标记。"}], "origin": _origin(), "at": AT})
    env = _accept(core, root_old, old["candidate_ids"][0])
    assert env["exit"] == 0 and env["result"]["status"] == "accepted"
    print(f"[V6-55 perf] audit200 max={p95:.3f}s")
    perf_gate.enforce(perf_results)
