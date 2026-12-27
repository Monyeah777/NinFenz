"""V7-50 装配说明报告（Assembly Explanation Report）e2e（14 道）。

S1 closed schema / fixtures / 错误码 / help / docs §112 / plan §10 / 纯 Python；
S2 由真实 V7-43 生产证明 + 真实门报告 + 可选真实缺口台账生成（不手写正文），确定性、幂等；
S3 仅实际 passed 门；已知缺口逐条列出，无台账→not_recorded 明确不假称全清；optional/audit_certification=false/disclaimer；
S4 默认 omit / --include / --omit / --no-report / attach / omit 重附 + 历史链（prev_report_digest）+ 幂等；
S5 verify 重读来源并重算整份报告：来源 receipt/gaps/门报告/输入变→stale，报告字段/human/attached/历史/digest 被改→invalid；
CLI 错误码、show/list/verify digest、性能、LF hygiene、V7-43/V7-49 fixture 回归。MCP/Studio 如实未做。
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import assembly_report as ar  # noqa: E402
from nf_app import build_receipt as brc  # noqa: E402
from nf_app import evidence_snapshot as es  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "assembly_report"
ROOT_FX = FX / "root"
SCHEMA_ROOT = SCHEMA_DIR / "assembly_report"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-50_ASSEMBLY_EXPLANATION_REPORT_TOP_BENCHMARK.md"
EX = loads_strict((FX / "examples.json").read_bytes())
ATT_ID = EX["attached"]["id"]
OMT_ID = EX["omitted"]["id"]
RECEIPT_ID = EX["receipt"]["id"]
RECEIPT_REL = EX["receipt"]["path"]
GAPS_REL = "assembly-gaps/gaps.json"
BY = EX["by"]
AT = EX["attached_at"]
MODULE = CLI_DIR / "nf_app" / "assembly_report.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "assembly_report_cmd.py"
TEST_FILE = Path(__file__).resolve()
SCHEMA_FOR = {
    "report": "nf-assembly-report.schema.json",
    "gaps": "nf-assembly-gaps-ledger.schema.json",
    "generate": "nf-assembly-report-generate-result.schema.json",
    "show": "nf-assembly-report-show.schema.json",
    "list": "nf-assembly-report-list.schema.json",
    "verify": "nf-assembly-report-verify.schema.json",
    "attach": "nf-assembly-report-attach-result.schema.json",
}
VALIDATORS: dict[str, Draft202012Validator] = {}
COND_KEYS = {"if", "then", "else", "not", "contains", "propertyNames", "dependentSchemas", "allOf", "anyOf", "oneOf"}
FORBIDDEN_MODULES = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http", "ftplib", "telnetlib"}


# --------------------------------------------------------------------------- helpers
def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        VALIDATORS[name] = Draft202012Validator(loads_strict((SCHEMA_ROOT / SCHEMA_FOR[name]).read_bytes()))
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = sorted(_v(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [e.message for e in errs][:5])


def _load(path: Path) -> dict:
    return loads_strict(Path(path).read_bytes())


def _write_canonical(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj) + bytes([10]))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _root(tmp_path: Path, sub: str = "root") -> Path:
    dst = tmp_path / sub
    shutil.copytree(ROOT_FX, dst)
    return dst


def _receipt_file(root: Path) -> Path:
    return root / RECEIPT_REL


def _gaps_file(root: Path) -> Path:
    return root / GAPS_REL


def _report_file(root: Path, rid: str) -> Path:
    return root / "assembly-reports" / (rid + ".json")


def _report_tree(root: Path) -> dict:
    d = root / "assembly-reports"
    out: dict = {}
    if d.is_dir():
        for f in sorted(d.iterdir()):
            if f.is_file():
                out[f.name] = (f.stat().st_mtime_ns, f.read_bytes())
    return out


def _run(*args: str):
    r = run_cli("--json", *args)
    return r, r.envelope()


def _gen(root: Path, *extra: str, receipt: str = RECEIPT_ID, at: str = AT, by: str = BY):
    return _run("assembly-report", "generate", receipt, "--root", str(root), "--by", by, "--at", at, *extra)


def _verify(root: Path, report=None):
    args = ["assembly-report", "verify"]
    if report is not None:
        args.append(str(report))
    args += ["--root", str(root)]
    return _run(*args)


def _show(root: Path, report):
    return _run("assembly-report", "show", str(report), "--root", str(root))


def _list(root: Path):
    return _run("assembly-report", "list", "--root", str(root))


def _attach(root: Path, report, *extra: str):
    return _run("assembly-report", "attach", str(report), "--root", str(root), *extra)


def _omit(root: Path, report, *extra: str):
    return _run("assembly-report", "omit", str(report), "--root", str(root), *extra)


def _issues_of(doc: dict) -> list[dict]:
    if isinstance(doc.get("items"), list):
        return [i for it in doc["items"] for i in it.get("issues", [])]
    return list(doc.get("issues") or [])


def _codes(doc: dict) -> list[str]:
    return [i["code"] for i in _issues_of(doc)]


def _closed(node, path: str = "#", cond: bool = False) -> None:
    if isinstance(node, dict):
        if not cond and (node.get("type") == "object" or "properties" in node):
            ap = node.get("additionalProperties")
            assert ap is False or isinstance(ap, dict), "open object at " + path
        for k, v in node.items():
            _closed(v, path + "/" + str(k), cond or k in COND_KEYS)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _closed(v, path + "/" + str(i), cond)


def _err_code(env: dict) -> str | None:
    return (env.get("error") or {}).get("code")


def _resign(doc: dict) -> dict:
    doc["report_digest"] = ar._report_digest(doc)
    return doc


def _ledger_empty(ledger_id: str = "gap_empty") -> dict:
    led = {"schema": "nf-assembly-gaps/1", "id": ledger_id, "recorded_at": "2026-12-19T12:50:00Z",
           "by": "human:alice", "gaps": []}
    led["ledger_digest"] = digest(led)
    return led


def _plan_text() -> str:
    return PLAN_DOC.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_help_docs_pure_python() -> None:
    assert len(ar.SCHEMA_FILES) == 7 and set(ar.SCHEMA_FILES) == set(SCHEMA_FOR.values())
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FOR.values())
    for name in SCHEMA_FOR.values():
        schema = json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        _closed(schema)
    assert EX["schema"] == "nf-assembly-examples/1" and EX["root"] == "root"
    # fixture 每个文件 sha256/bytes 按最终 LF 磁盘字节复算；全部 UTF-8 无 BOM + LF，清单与磁盘集合一致
    for rel, meta in EX["files"].items():
        p = ROOT_FX / rel
        assert p.is_file(), rel
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, rel
        if rel.startswith("assembly-") or rel == "examples.json":
            assert raw.endswith(bytes([10])), rel
        assert meta["bytes"] == len(raw) and meta["sha256"] == _sha(raw), rel
    assert sorted(p.relative_to(ROOT_FX).as_posix() for p in ROOT_FX.rglob("*") if p.is_file()) == sorted(EX["files"])
    # 主报告 fixture：真实字段 + 声明 + 历史 + digest
    att = _load(_report_file(ROOT_FX, ATT_ID))
    omt = _load(_report_file(ROOT_FX, OMT_ID))
    _validate("report", att)
    _validate("report", omt)
    rec = _load(_receipt_file(ROOT_FX))
    assert att["id"] == ATT_ID and att["schema"] == "nf-assembly-report/1"
    assert att["optional"] is True and att["audit_certification"] is False
    assert att["disclaimer"] == ar.DISCLAIMER == "本报告为可选装配说明，不是审计或认证结论。"
    assert att["order_id"] == EX["expected"]["order_id"] == "po_buildreceipt-demo"
    assert att["deliverable_id"] == EX["deliverable_id"] and att["generated_at"] == AT and att["by"] == "human:alice"
    assert att["sources"]["receipt"] == EX["receipt"]
    assert att["sources"]["gaps_ledger"] == EX["ledger"]
    assert att["inputs"] == EX["expected"]["inputs"] == rec["inputs"]
    assert att["recipe_lock"] == EX["expected"]["recipe_lock"] == rec["recipe_lock"]
    assert att["steps"] == rec["steps"] and [s["id"] for s in att["steps"]] == ["S01", "S02"]
    assert att["gates_passed"] == EX["expected"]["gates_passed"]
    assert [g["id"] for g in att["gates_passed"]] == ["evidence", "style"]
    assert all(g["status"] == "passed" for g in att["gates_passed"])
    for g in att["gates_passed"]:
        assert g["report_digest"] == _sha((ROOT_FX / g["path"]).read_bytes()) and g["bytes"] == (ROOT_FX / g["path"]).stat().st_size
    assert att["known_gaps"] == EX["expected"]["known_gaps"]
    assert [g["status"] for g in att["known_gaps"]] == ["open", "open", "resolved"]
    assert [g["kind"] for g in att["known_gaps"]] == ["unresolved", "warning", "limitation"]
    assert att["counts"] == EX["expected"]["counts"] == {"inputs": 2, "steps": 2, "gates_passed": 2, "known_gaps": 3, "known_gaps_open": 2}
    assert att["gaps_state"] == "recorded" and att["gaps_note"] == EX["expected"]["gaps_note"]
    assert att["attached"] is True and att["attach_policy"] == "include" and "omit_reason" not in att
    assert att["attachment_history"] == [{"seq": 1, "action": "include", "attached": True, "at": AT, "by": "human:alice", "prev_report_digest": None}]
    assert att["report_digest"] == EX["attached"]["report_digest"] == digest({k: v for k, v in att.items() if k != "report_digest"})
    assert att["id"] == ar._report_id(att["sources"], att["deliverable_id"])
    assert ar._state_digest(att, 1) == att["report_digest"]
    human = att["human"]
    for word in (ar.DISCLAIMER, "不是审计或认证结论", "audit_certification=false", "已通过的门", "evidence", "style",
                 "g_scope-partial", "g_tone-heading", "g_legacy-toc", "build-receipt/inputs/brief.md", "rcp-star-bridge-release"):
        assert word in human, word
    assert att["human"] == ar.render_report({k: v for k, v in att.items() if k != "report_digest"})
    # omitted fixture：无台账→未登记；attached=false + omit_reason + omit 历史
    assert omt["id"] == OMT_ID and omt["attached"] is False and omt["attach_policy"] == "omit"
    assert omt["omit_reason"] == EX["omitted"]["omit_reason"] and "gaps_ledger" not in omt["sources"]
    assert omt["gaps_state"] == "not_recorded" and omt["known_gaps"] == []
    assert omt["counts"]["known_gaps"] == 0 and omt["counts"]["known_gaps_open"] == 0
    assert "未登记" in omt["gaps_note"] and "不能据此声称没有已知缺口" in omt["gaps_note"]
    assert omt["gaps_note"] == EX["omitted"]["gaps_note"] and "未登记" in omt["human"]
    assert omt["attachment_history"] == [{"seq": 1, "action": "omit", "attached": False, "at": EX["omitted_at"], "by": "human:alice",
                                          "prev_report_digest": None, "reason": omt["omit_reason"]}]
    assert omt["report_digest"] == EX["omitted"]["report_digest"] == digest({k: v for k, v in omt.items() if k != "report_digest"})
    assert att["id"] != omt["id"] and att["report_digest"] != omt["report_digest"]
    # 错误码登记且唯一
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in reg["codes"]]
    assert len(codes) == len(set(codes))
    by_code = {c["code"]: c for c in reg["codes"]}
    want_exit = {"NF-ASR-001": 1, "NF-ASR-002": 2, "NF-ASR-003": 3, "NF-ASR-004": 1, "NF-ASR-005": 1}
    assert {k: by_code[k]["exit"] for k in want_exit} == want_exit
    for k in want_exit:
        assert by_code[k]["message"] and by_code[k]["fix"] and by_code[k]["severity"] == "error"
        assert "assembly-report" in by_code[k]["message"] or "NF-ASR" in by_code[k]["message"]
    # help 全子命令
    h = run_cli("assembly-report", "--help")
    assert h.returncode == 0
    flat_h = "".join(h.stdout.split())
    for word in ("generate", "show", "list", "attach", "omit", "verify", "nf-assembly-report/1", "--include", "--omit", "--no-report",
                 "report_digest", "stale", "tamper", "MCP/Studio"):
        assert word in flat_h, word
    for sub, words in (
        ("generate", ["--gaps", "--deliverable", "--include", "--omit", "--no-report", "--omit-reason", "--by", "--at", "nf-assembly-report/1", "nf-assembly-gaps/1", "audit_certification", "gaps_state", "not_recorded", "stale", "NF-ASR-005", "asr_"]),
        ("show", ["nf-assembly-report-show/1", "show_digest", "report_digest", "stale", "invalid", "NF-ASR-003"]),
        ("list", ["nf-assembly-report-list/1", "list_digest", "stale", "invalid", "assembly-reports"]),
        ("attach", ["attachment_history", "prev_report_digest", "attach_policy", "nf-assembly-report-attach-result/1", "stale", "NF-ASR-003"]),
        ("omit", ["omit_reason", "attachment_history", "prev_report_digest", "attached=false", "nf-assembly-report-attach-result/1", "不阻交付"]),
        ("verify", ["nf-assembly-report-verify/1", "verify_digest", "stale", "invalid", "source_receipt_changed", "gaps_ledger_changed", "report_recompute_mismatch", "attachment_history", "NF-ASR-004", "assembly-reports"]),
    ):
        hs = run_cli("assembly-report", sub, "--help")
        assert hs.returncode == 0, (sub, hs.stderr[:300])
        flat = "".join(hs.stdout.split())
        for w in words:
            assert w in flat, (sub, w)
    # docs §112 + plan §10 + 未做声明
    doc = CLI_DOC.read_text(encoding="utf-8")
    assert "## 112. `nf assembly-report` 子命令" in doc
    tail = doc.split("## 112. `nf assembly-report` 子命令", 1)[1]
    for word in ("nf-assembly-report/1", "nf-assembly-gaps/1", "nf-assembly-report-generate-result/1",
                 "nf-assembly-report-show/1", "nf-assembly-report-list/1", "nf-assembly-report-verify/1",
                 "nf-assembly-report-attach-result/1", "NF-ASR-001", "NF-ASR-002", "NF-ASR-003", "NF-ASR-004", "NF-ASR-005",
                 "--include", "--omit", "--no-report", "audit_certification", "disclaimer", "gaps_state", "not_recorded",
                 "report_digest", "attach", "omit", "stale", "tamper", "MCP/Studio 如实未做", "T01", "T14"):
        assert word in tail, word
    plan = _plan_text()
    assert "## 10. 执行记录（V7-50" in plan and "task-118" in plan and "14 道" in plan
    # 纯 Python：两模块均无 subprocess/tempfile/shutil/网络；命令模块不直接写盘
    for path in (MODULE, CMD_MODULE):
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        mods: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                mods.add((node.module or "").split(".")[0])
        assert not (mods & FORBIDDEN_MODULES), (path.name, mods & FORBIDDEN_MODULES)
        if path == CMD_MODULE:
            for bad in (".write_bytes(", ".write_text(", "builtins.open(", "io.open(", "os.makedirs", "mkdir("):
                assert bad not in src, bad



# --------------------------------------------------------------------------- T02
def test_t02_generate_from_real_records_deterministic_idempotent(tmp_path: Path) -> None:
    root = _root(tmp_path, "t02")
    rec = _load(_receipt_file(root))
    # 同参（与 fixture 相同）→ 同 id 同内容幂等：changed=false 零写
    res0 = ar.generate(RECEIPT_ID, root=root, gaps=GAPS_REL, deliverable=EX["deliverable_id"], by=BY, at=AT, include=True)
    _validate("generate", res0)
    assert res0["changed"] is False and res0["action"] == "unchanged"
    assert res0["id"] == ATT_ID and res0["report_digest"] == EX["attached"]["report_digest"]
    before = _report_tree(root)
    # 删掉 tmp 副本里的旧报告后由记录重新生成：字节与 fixture 相同（确定性、不手写）
    shutil.rmtree(root / "assembly-reports")
    res = ar.generate("build-receipt/receipts/brc_c1798144e642efb7.json", root=root, gaps=GAPS_REL,
                      deliverable=EX["deliverable_id"], by=BY, at=AT, include=True)
    _validate("generate", res)
    assert res["changed"] is True and res["action"] == "generated"
    assert res["id"] == ATT_ID and res["report_digest"] == EX["attached"]["report_digest"]
    _validate("report", res["report"])
    out = _report_file(root, res["id"])
    raw = out.read_bytes()
    assert raw == canonical_bytes(res["report"]) + bytes([10]) and b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf")
    assert raw == before[ATT_ID + ".json"][1]
    rep = _load(out)
    # 输入/做法锁/步骤/门实际值 == 真实记录/真实文件（非手写）
    assert rep["inputs"] == rec["inputs"] == _load(_receipt_file(root))["inputs"]
    assert rep["recipe_lock"] == rec["recipe_lock"]
    assert rep["steps"] == rec["steps"]
    assert len(rep["gates_passed"]) == len(rec["gates"]) == 2
    for g, gt in zip(rep["gates_passed"], rec["gates"]):
        assert g["id"] == gt["id"] and g["status"] == "passed" == gt["status"]
        assert g["report_digest"] == gt["report_digest"] and g["bytes"] == gt["bytes"] and g["path"] == gt["path"]
        actual = _load(root / gt["path"])
        graw = (root / gt["path"]).read_bytes()
        assert g["report_digest"] == _sha(graw) and g["bytes"] == len(graw)
        assert g["rule"] == actual["rule"] and g["summary"] == actual["summary"]
        assert g["at"] == actual["at"] and g["by"] == actual["by"] and actual["status"] == "passed"
    assert [g["id"] for g in rep["gates_passed"]] == ["evidence", "style"]
    assert rep["inputs"][0]["sha256"] == _sha((root / "build-receipt/inputs/brief.md").read_bytes())
    assert rep["recipe_lock"]["sha256"] == _sha((root / "build-receipt/recipe.lock.json").read_bytes())
    # 换 --at / --deliverable → 新 id 新报告；来源派生字段一致，摘要确定
    res2 = ar.generate(RECEIPT_ID, root=root, gaps=GAPS_REL, deliverable="deliverable:alt", by=BY,
                       at="2026-12-19T12:41:00Z", include=True)
    _validate("generate", res2)
    rep2 = res2["report"]
    _validate("report", rep2)
    assert res2["changed"] is True and res2["id"] != ATT_ID and rep2["deliverable_id"] == "deliverable:alt"
    assert rep2["generated_at"] == "2026-12-19T12:41:00Z"
    for k in ("inputs", "recipe_lock", "steps", "gates_passed", "known_gaps", "counts", "gaps_state", "gaps_note", "sources"):
        assert rep2[k] == rep[k], k
    assert rep2["report_digest"] == digest({k: v for k, v in rep2.items() if k != "report_digest"})
    assert ar.verify(res2["id"], root=root)["state"] == "current"
    res2b = ar.generate(RECEIPT_ID, root=root, gaps=GAPS_REL, deliverable="deliverable:alt", by=BY,
                        at="2026-12-19T12:41:00Z", include=True)
    assert res2b["changed"] is False and res2b["report_digest"] == res2["report_digest"]


# --------------------------------------------------------------------------- T03
def test_t03_gates_passed_only_actual_passed(tmp_path: Path) -> None:
    root = _root(tmp_path, "t03")
    before = _report_tree(root)
    gp = root / "build-receipt/gates/style.json"
    orig = gp.read_bytes()
    g = _load(gp)
    g["status"] = "failed"
    g["gate_digest"] = digest({k: v for k, v in g.items() if k != "gate_digest"})
    _write_canonical(gp, g)
    # 门报告失败 → generate 拒绝（不能把失败门写成 passed；零写）
    with pytest.raises(AppError) as ei:
        ar.generate(RECEIPT_ID, root=root, gaps=GAPS_REL, deliverable="deliverable:gate-failed", by=BY, at=AT, include=True)
    assert ei.value.code == "NF-ASR-003"
    r, env = _gen(root, "--include", "--gaps", GAPS_REL, "--deliverable", "deliverable:gate-failed2")
    assert r.returncode == 3 and _err_code(env) == "NF-ASR-003"
    assert _report_tree(root) == before
    # 旧报告此刻 stale（门报告字节变），不会把旧门继续当已过
    v_gate = ar.verify(ATT_ID, root=root)
    assert v_gate["state"] == "stale" and ar.failure_code(v_gate) == "NF-ASR-004" and "gate_report_changed" in _codes(v_gate)
    # 恢复真实 passed 门报告 → 旧报告重新 current
    gp.write_bytes(orig)
    v = ar.verify(ATT_ID, root=root)
    assert v["state"] == "current" and v["items"][0]["issues"] == []
    # 新生成的报告只可能来自真实 passed 门
    res = ar.generate(RECEIPT_ID, root=root, gaps=GAPS_REL, deliverable="deliverable:gate-ok", by=BY, at=AT, include=True)
    _validate("report", res["report"])
    for gg in res["report"]["gates_passed"]:
        actual = _load(root / gg["path"])
        assert gg["status"] == "passed" == actual["status"]
        assert gg["report_digest"] == _sha((root / gg["path"]).read_bytes())
    # 把门报告改成 failed 但不重签 gate_digest（只改 status）→ generate 拒绝
    g2 = _load(gp)
    g2["status"] = "failed"
    _write_canonical(gp, g2)
    with pytest.raises(AppError) as ei2:
        ar.generate(RECEIPT_ID, root=root, gaps=GAPS_REL, deliverable="deliverable:gate-failed3", by=BY, at=AT, include=True)
    assert ei2.value.code in ("NF-ASR-003", "NF-ASR-005")
    assert _report_file(root, "asr_" + "0" * 16).exists() is False
    gp.write_bytes(orig)


# --------------------------------------------------------------------------- T04
def test_t04_known_gaps_listed_or_explicitly_not_recorded(tmp_path: Path) -> None:
    root = _root(tmp_path, "t04")
    # 已知缺口逐条列出（含 resolved），open 数准确
    att = _load(_report_file(root, ATT_ID))
    assert [x["id"] for x in att["known_gaps"]] == ["g_scope-partial", "g_tone-heading", "g_legacy-toc"]
    assert att["counts"]["known_gaps"] == 3 and att["counts"]["known_gaps_open"] == 2
    assert att["gaps_state"] == "recorded"
    assert att["known_gaps"][0]["kind"] == "unresolved" and att["known_gaps"][0]["status"] == "open"
    assert "未隐藏" in att["gaps_note"] or "不隐藏" in att["gaps_note"]
    # 无台账 → not_recorded，明确未登记，不假称全清
    res = ar.generate(RECEIPT_ID, root=root, deliverable="deliverable:no-gaps", by=BY,
                      at="2026-12-19T13:00:00Z", include=True)
    _validate("report", res["report"])
    rep = res["report"]
    assert "gaps_ledger" not in rep["sources"] and rep["gaps_state"] == "not_recorded"
    assert rep["known_gaps"] == [] and rep["counts"]["known_gaps"] == 0 and rep["counts"]["known_gaps_open"] == 0
    assert "未登记" in rep["gaps_note"] and "不能据此声称没有已知缺口" in rep["gaps_note"]
    assert "未登记" in rep["human"] and "不能据此声称没有已知缺口" in rep["human"]
    assert rep["attached"] is True and ar.verify(res["id"], root=root)["state"] == "current"
    # 已登记但空台账 → recorded 0 条，注明不代表已独立验证无缺口
    _write_canonical(root / "assembly-gaps" / "empty.json", _ledger_empty())
    res2 = ar.generate(RECEIPT_ID, root=root, gaps="assembly-gaps/empty.json", deliverable="deliverable:empty-gaps",
                       by=BY, at="2026-12-19T13:05:00Z", include=True)
    _validate("report", res2["report"])
    rep2 = res2["report"]
    assert rep2["gaps_state"] == "recorded" and rep2["known_gaps"] == []
    assert rep2["sources"]["gaps_ledger"]["id"] == "gap_empty"
    assert "0 条已知缺口" in rep2["gaps_note"] and "不代表已独立验证无缺口" in rep2["gaps_note"]
    assert ar.verify(res2["id"], root=root)["state"] == "current"
    # 台账变（新增缺口并重签 ledger_digest）→ 关联报告 stale；无台账报告不受影响；恢复→current
    gp = _gaps_file(root)
    orig = gp.read_bytes()
    led = _load(gp)
    led["gaps"].append({"id": "g_new-risk", "kind": "warning", "status": "open", "summary": "新增已知缺口，必须可见。"})
    led["ledger_digest"] = digest({k: v for k, v in led.items() if k != "ledger_digest"})
    _write_canonical(gp, led)
    r, env = _verify(root, ATT_ID)
    assert r.returncode == 1 and _err_code(env) == "NF-ASR-004"
    assert env["result"]["state"] == "stale" and "gaps_ledger_changed" in _codes(env["result"])
    assert ar.verify(OMT_ID, root=root)["state"] == "current"
    gp.write_bytes(orig)
    assert ar.verify(ATT_ID, root=root)["state"] == "current"


# --------------------------------------------------------------------------- T05
def test_t05_disclaimer_optional_not_audit_or_certification(tmp_path: Path) -> None:
    root = _root(tmp_path, "t05")
    rep = _load(_report_file(root, ATT_ID))
    assert rep["optional"] is True and rep["audit_certification"] is False
    assert rep["disclaimer"] == ar.DISCLAIMER
    for word in (ar.DISCLAIMER, "不是审计或认证结论", "audit_certification=false", "optional=true"):
        assert word in rep["human"], word
    # 不接受手写 summary / audit 名义参数
    before = _report_tree(root)
    for flag, val in (("--summary", "审计通过"), ("--audit", "true"), ("--certified", "true")):
        r = run_cli("assembly-report", "generate", RECEIPT_ID, "--root", str(root), "--by", BY, "--at", AT,
                    "--include", "--deliverable", "deliverable:manual", flag, val)
        assert r.returncode != 0 and _report_tree(root) == before, flag
    # audit_certification → true 并重签 → invalid
    p = _report_file(root, ATT_ID)
    orig = p.read_bytes()
    d = _load(p)
    d["audit_certification"] = True
    _write_canonical(p, _resign(d))
    v = ar.verify(ATT_ID, root=root)
    assert v["state"] == "invalid" and ar.failure_code(v) == "NF-ASR-003"
    assert "report_schema_invalid" in _codes(v) or "report_recompute_mismatch" in _codes(v)
    p.write_bytes(orig)
    # disclaimer 改成审计/认证宣称并重签 → invalid（schema const + 重算）
    d = _load(p)
    d["disclaimer"] = "本报告已通过审计认证，是审计结论。"
    _write_canonical(p, _resign(d))
    v = ar.verify(ATT_ID, root=root)
    assert v["state"] == "invalid" and ar.failure_code(v) == "NF-ASR-003"
    assert any(c in _codes(v) for c in ("report_schema_invalid", "report_recompute_mismatch", "human_recompute_mismatch"))
    p.write_bytes(orig)
    # optional → false 并重签 → invalid
    d = _load(p)
    d["optional"] = False
    _write_canonical(p, _resign(d))
    v = ar.verify(ATT_ID, root=root)
    assert v["state"] == "invalid" and ar.failure_code(v) == "NF-ASR-003"
    p.write_bytes(orig)
    assert ar.verify(ATT_ID, root=root)["state"] == "current"
    # non-JSON generate 输出同样带声明、不出现认证宣称
    r = run_cli("assembly-report", "generate", RECEIPT_ID, "--root", str(root), "--by", BY, "--at", AT,
                "--include", "--deliverable", "deliverable:disclaim-cli")
    assert r.returncode == 0, r.stderr[:500]
    assert ar.DISCLAIMER in r.stdout and "不是审计或认证结论" in r.stdout and "已通过审计认证" not in r.stdout


# --------------------------------------------------------------------------- T06
def test_t06_include_attaches_true_with_history(tmp_path: Path) -> None:
    root = _root(tmp_path, "t06")
    r, env = _gen(root, "--include", "--gaps", GAPS_REL, "--deliverable", "deliverable:include-case")
    assert r.returncode == 0 and env["ok"] is True
    res = env["result"]
    _validate("generate", res)
    assert res["action"] == "generated" and res["changed"] is True and res["attached"] is True
    assert "omit_reason" not in res and res["id"].startswith("asr_") and len(res["id"]) == 20
    rep = res["report"]
    _validate("report", rep)
    assert rep["attached"] is True and rep["attach_policy"] == "include" and "omit_reason" not in rep
    assert rep["attachment_history"] == [{"seq": 1, "action": "include", "attached": True, "at": AT, "by": BY,
                                          "prev_report_digest": None}]
    assert rep["generated_at"] == AT and rep["by"] == BY
    assert rep["counts"] == {"inputs": 2, "steps": 2, "gates_passed": 2, "known_gaps": 3, "known_gaps_open": 2}
    p = _report_file(root, res["id"])
    raw = p.read_bytes()
    assert raw == canonical_bytes(rep) + bytes([10]) and b"\r" not in raw
    assert res["report_digest"] == rep["report_digest"] == digest({k: v for k, v in rep.items() if k != "report_digest"})
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    v = ar.verify(res["id"], root=root)
    assert v["state"] == "current" and v["items"][0]["attached"] is True and v["items"][0]["issues"] == []
    r2, env2 = _show(root, res["id"])
    assert r2.returncode == 0 and env2["result"]["state"] == "current" and env2["result"]["attached"] is True
    assert "已附加到交付" in env2["result"]["human"]
    v_all = ar.verify(root=root)
    assert v_all["state"] == "current" and v_all["counts"]["current"] == 3
    assert ar.list_reports(root=root)["counts"]["attached"] == 2


# --------------------------------------------------------------------------- T07
def test_t07_omit_no_report_default_detached_no_error(tmp_path: Path) -> None:
    root = _root(tmp_path, "t07")
    # 默认：可选说明默认不附随（include=None）
    res = ar.generate(RECEIPT_ID, root=root, deliverable="deliverable:default-omit", by=BY, at=AT)
    _validate("generate", res)
    rep = res["report"]
    _validate("report", rep)
    assert res["action"] == "generated" and res["changed"] is True and res["attached"] is False
    assert res["omit_reason"] == ar.DEFAULT_OMIT_REASON == "not_included_by_default"
    assert rep["attached"] is False and rep["attach_policy"] == "omit" and rep["omit_reason"] == res["omit_reason"]
    h0 = rep["attachment_history"][0]
    assert h0 == {"seq": 1, "action": "omit", "attached": False, "at": AT, "by": BY,
                  "prev_report_digest": None, "reason": rep["omit_reason"]}
    assert "未附加到交付" in rep["human"] and rep["omit_reason"] in rep["human"] and "不影响交付" in rep["human"]
    assert ar.verify(res["id"], root=root)["state"] == "current"
    # --no-report + 明确理由
    r, env = _gen(root, "--no-report", "--omit-reason", "接收方不需要说明", "--deliverable", "deliverable:no-report")
    assert r.returncode == 0 and env["ok"] is True
    res2 = env["result"]
    _validate("generate", res2)
    assert res2["attached"] is False and res2["omit_reason"] == "接收方不需要说明"
    assert res2["report"]["attached"] is False and res2["report"]["attach_policy"] == "omit"
    assert res2["report"]["omit_reason"] == "接收方不需要说明"
    assert res2["report"]["attachment_history"][0]["action"] == "omit"
    assert res2["report"]["attachment_history"][0]["reason"] == "接收方不需要说明"
    # --omit 不给理由 → 默认 not_included_by_default
    r, env = _gen(root, "--omit", "--deliverable", "deliverable:omit-default")
    assert r.returncode == 0 and env["ok"] is True
    res3 = env["result"]
    assert res3["attached"] is False and res3["omit_reason"] == ar.DEFAULT_OMIT_REASON
    # 全部报告 current：关闭可选说明不影响交付/不报错阻交付
    v = ar.verify(root=root)
    assert v["state"] == "current" and v["counts"] == {"reports": 5, "current": 5, "invalid": 0, "stale": 0, "issues": 0}
    lst = ar.list_reports(root=root)
    _validate("list", lst)
    omitted = [x for x in lst["reports"] if x["id"] in (res["id"], res2["id"], res3["id"])]
    assert len(omitted) == 3 and all(x["attached"] is False and x["state"] == "current" for x in omitted)
    by_id = {x["id"]: x for x in lst["reports"]}
    assert by_id[res2["id"]]["omit_reason"] == "接收方不需要说明"
    # --include 与 --omit/--no-report 互斥（argparse 非 0，零写）；--include 带 --omit-reason → 001
    before = _report_tree(root)
    for other in ("--omit", "--no-report"):
        r = run_cli("assembly-report", "generate", RECEIPT_ID, "--root", str(root), "--by", BY, "--at", AT,
                    "--include", other, "--deliverable", "deliverable:conflict")
        assert r.returncode != 0 and _report_tree(root) == before, other
    with pytest.raises(AppError) as ei:
        ar.generate(RECEIPT_ID, root=root, deliverable="deliverable:conflict2", by=BY, at=AT, include=True, omit_reason="x")
    assert ei.value.code == "NF-ASR-001" and _report_tree(root) == before


# --------------------------------------------------------------------------- T08
def test_t08_attach_omit_lifecycle_history_chain_idempotent(tmp_path: Path) -> None:
    root = _root(tmp_path, "t08")
    orig = EX["attached"]["report_digest"]
    r, env = _omit(root, ATT_ID, "--reason", "收件方暂不需要说明", "--by", "human:alice", "--at", "2026-12-19T13:00:00Z")
    assert r.returncode == 0 and env["ok"] is True
    res = env["result"]
    _validate("attach", res)
    assert res["action"] == "omit" and res["changed"] is True and res["attached"] is False
    assert res["omit_reason"] == "收件方暂不需要说明" and res["id"] == ATT_ID
    assert res["prev_report_digest"] == orig and res["report_digest"] != orig
    assert res["result_digest"] == digest({k: v for k, v in res.items() if k != "result_digest"})
    rep = res["report"]
    _validate("report", rep)
    assert rep["attached"] is False and rep["attach_policy"] == "omit" and rep["omit_reason"] == "收件方暂不需要说明"
    hist = rep["attachment_history"]
    assert len(hist) == 2 and hist[0] == {"seq": 1, "action": "include", "attached": True, "at": AT, "by": "human:alice", "prev_report_digest": None}
    h = hist[-1]
    assert h == {"seq": 2, "action": "omit", "attached": False, "at": "2026-12-19T13:00:00Z", "by": "human:alice",
                 "prev_report_digest": orig, "reason": "收件方暂不需要说明"}
    p = _report_file(root, ATT_ID)
    raw1 = p.read_bytes()
    assert raw1 == canonical_bytes(rep) + bytes([10]) and b"\r" not in raw1
    assert ar.verify(ATT_ID, root=root)["state"] == "current"
    # 可重新附：attach 后 attached=true、移除 omit_reason、追加 attach 历史
    r, env = _attach(root, ATT_ID, "--reason", "收件方重新索取", "--by", "human:alice", "--at", "2026-12-19T13:05:00Z")
    assert r.returncode == 0 and env["ok"] is True
    res2 = env["result"]
    _validate("attach", res2)
    assert res2["action"] == "attach" and res2["changed"] is True and res2["attached"] is True and "omit_reason" not in res2
    assert res2["prev_report_digest"] == res["report_digest"] and res2["report_digest"] != res["report_digest"]
    rep2 = res2["report"]
    _validate("report", rep2)
    assert rep2["attached"] is True and rep2["attach_policy"] == "include" and "omit_reason" not in rep2
    hist = rep2["attachment_history"]
    assert len(hist) == 3 and hist[-1]["seq"] == 3 and hist[-1]["action"] == "attach" and hist[-1]["attached"] is True
    assert hist[-1]["reason"] == "收件方重新索取" and hist[-1]["prev_report_digest"] == res["report_digest"]
    assert hist[-1]["at"] == "2026-12-19T13:05:00Z" and hist[-1]["by"] == "human:alice"
    raw2 = p.read_bytes()
    assert raw2 == canonical_bytes(rep2) + bytes([10]) and ar.verify(ATT_ID, root=root)["state"] == "current"
    # 已 attached 再 attach → 幂等 changed=false 零写、不加历史
    res3 = ar.attach(ATT_ID, root=root)
    _validate("attach", res3)
    assert res3["changed"] is False and res3["action"] == "attach" and res3["attached"] is True
    assert res3["report_digest"] == res2["report_digest"] == res3["prev_report_digest"]
    assert len(res3["report"]["attachment_history"]) == 3 and p.read_bytes() == raw2
    # 再 omit → 第 4 条历史；prev_report_digest 链可复算
    res4 = ar.omit(ATT_ID, root=root, reason="再次关闭")
    _validate("attach", res4)
    assert res4["changed"] is True and res4["attached"] is False and res4["omit_reason"] == "再次关闭"
    assert res4["prev_report_digest"] == res2["report_digest"]
    rep4 = res4["report"]
    hist = rep4["attachment_history"]
    assert len(hist) == 4 and [x["action"] for x in hist] == ["include", "omit", "attach", "omit"]
    for k in range(2, len(hist) + 1):
        assert ar._state_digest(rep4, k - 1) == hist[k - 1]["prev_report_digest"], k
    assert ar._state_digest(rep4, 1) == orig
    assert ar._state_digest(rep4, 2) == res["report_digest"]
    assert ar._state_digest(rep4, 3) == res2["report_digest"]
    assert ar._state_digest(rep4, 4) == res4["report_digest"]
    assert ar.verify(ATT_ID, root=root)["state"] == "current"
    # 原始参数重新 generate：同 id 不同内容 → 005 拒绝覆盖、零写
    raw4 = p.read_bytes()
    with pytest.raises(AppError) as ei:
        ar.generate(RECEIPT_ID, root=root, gaps=GAPS_REL, deliverable=EX["deliverable_id"], by=BY, at=AT, include=True)
    assert ei.value.code == "NF-ASR-005" and p.read_bytes() == raw4
    assert ar.verify(ATT_ID, root=root)["state"] == "current"


# --------------------------------------------------------------------------- T09
def test_t09_verify_show_list_digests_and_empty_root(tmp_path: Path) -> None:
    root = _root(tmp_path, "t09")
    v = ar.verify(root=root)
    _validate("verify", v)
    assert v["schema"] == "nf-assembly-report-verify/1" and v["scope"] == {"kind": "root", "report": None}
    assert v["verified"] is True and v["state"] == "current"
    assert v["counts"] == {"reports": 2, "current": 2, "invalid": 0, "stale": 0, "issues": 0}
    assert v["verify_digest"] == digest({k: x for k, x in v.items() if k != "verify_digest"})
    assert {it["id"] for it in v["items"]} == {ATT_ID, OMT_ID}
    r, env = _verify(root)
    assert r.returncode == 0 and env["ok"] is True and env["result"]["state"] == "current"
    assert env["result"]["verify_digest"] == v["verify_digest"]
    v1 = ar.verify(ATT_ID, root=root)
    _validate("verify", v1)
    assert v1["scope"]["kind"] == "report" and v1["scope"]["report"].endswith(ATT_ID + ".json")
    assert v1["counts"] == {"reports": 1, "current": 1, "invalid": 0, "stale": 0, "issues": 0}
    it = v1["items"][0]
    assert it["kind"] == "assembly_report" and it["valid"] is True and it["attached"] is True and it["issues"] == []
    assert it["report_digest"] == EX["attached"]["report_digest"] and it["order_id"] == "po_buildreceipt-demo"
    # show：与 verify 同一套校验 + 可读说明
    s = ar.show_report(ATT_ID, root=root)
    _validate("show", s)
    assert s["state"] == "current" and s["verified"] is True and s["id"] == ATT_ID and s["attached"] is True
    assert s["report_digest"] == EX["attached"]["report_digest"] and s["issues"] == []
    assert s["human"] == _load(_report_file(root, ATT_ID))["human"]
    assert s["show_digest"] == digest({k: x for k, x in s.items() if k != "show_digest"})
    # list：逐份校验、attached/omitted 计数、issue_codes
    lst = ar.list_reports(root=root)
    _validate("list", lst)
    assert lst["counts"] == {"reports": 2, "current": 2, "invalid": 0, "stale": 0, "attached": 1, "omitted": 1}
    rows = {x["id"]: x for x in lst["reports"]}
    assert rows[ATT_ID]["attached"] is True and rows[ATT_ID]["omit_reason"] is None and rows[ATT_ID]["issue_codes"] == []
    assert rows[OMT_ID]["attached"] is False and rows[OMT_ID]["omit_reason"] == EX["omitted"]["omit_reason"]
    assert rows[OMT_ID]["state"] == "current" and rows[OMT_ID]["order_id"] == "po_buildreceipt-demo"
    assert lst["list_digest"] == digest({k: x for k, x in lst.items() if k != "list_digest"})
    # 确定性：同源同参 digest 稳定
    assert ar.verify(root=root)["verify_digest"] == v["verify_digest"]
    assert ar.verify(ATT_ID, root=root)["verify_digest"] == v1["verify_digest"]
    # 空/缺失 root → 空清单 exit0 不建目录
    empty = tmp_path / "empty"
    empty.mkdir()
    before = sorted(q.relative_to(empty).as_posix() for q in empty.rglob("*"))
    v0 = ar.verify(root=empty)
    _validate("verify", v0)
    assert v0["state"] == "current" and v0["verified"] is True and v0["items"] == []
    assert v0["counts"] == {"reports": 0, "current": 0, "invalid": 0, "stale": 0, "issues": 0}
    l0 = ar.list_reports(root=empty)
    _validate("list", l0)
    assert l0["counts"] == {"reports": 0, "current": 0, "invalid": 0, "stale": 0, "attached": 0, "omitted": 0}
    after = sorted(q.relative_to(empty).as_posix() for q in empty.rglob("*"))
    assert before == after and not (empty / "assembly-reports").exists()
    r, env = _verify(empty)
    assert r.returncode == 0 and env["result"]["counts"]["reports"] == 0
    # 不存在的报告 → 002
    unknown = "asr_" + "0" * 16
    with pytest.raises(AppError) as ei:
        ar.verify(unknown, root=root)
    assert ei.value.code == "NF-ASR-002"
    r, env = _verify(root, unknown)
    assert r.returncode == 2 and _err_code(env) == "NF-ASR-002"
    r, env = _show(root, unknown)
    assert r.returncode == 2 and _err_code(env) == "NF-ASR-002"
    r, env = _verify(root, root / "assembly-reports" / "nope.json")
    assert r.returncode == 2 and _err_code(env) == "NF-ASR-002"


# --------------------------------------------------------------------------- T10
def test_t10_source_changes_make_report_stale_and_restore(tmp_path: Path) -> None:
    root = _root(tmp_path, "t10")
    def current() -> bool:
        return ar.verify(ATT_ID, root=root)["state"] == "current"
    rp = _receipt_file(root)
    rorig = rp.read_bytes()
    # 来源 receipt 变 → stale 004；show stale；attach 拒绝零写；恢复 → current
    rp.write_bytes(rorig + bytes([10]))
    r, env = _verify(root, ATT_ID)
    assert r.returncode == 1 and _err_code(env) == "NF-ASR-004"
    assert env["result"]["state"] == "stale" and "source_receipt_changed" in _codes(env["result"])
    s = ar.show_report(ATT_ID, root=root)
    assert s["state"] == "stale" and s["verified"] is False and "source_receipt_changed" in _codes(s)
    before = _report_tree(root)
    with pytest.raises(AppError) as ei:
        ar.attach(ATT_ID, root=root, reason="x")
    assert ei.value.code == "NF-ASR-004" and _report_tree(root) == before
    rp.write_bytes(rorig)
    assert current()
    # 来源 gaps 台账变 → stale；删 → stale；恢复 → current
    gp = _gaps_file(root)
    gorig = gp.read_bytes()
    led = _load(gp)
    led["gaps"].append({"id": "g_new-risk", "kind": "warning", "status": "open", "summary": "新增已知缺口，必须可见。"})
    led["ledger_digest"] = digest({k: v for k, v in led.items() if k != "ledger_digest"})
    _write_canonical(gp, led)
    v = ar.verify(ATT_ID, root=root)
    assert v["state"] == "stale" and "gaps_ledger_changed" in _codes(v)
    gp.write_bytes(gorig)
    assert current()
    gp.unlink()
    v = ar.verify(ATT_ID, root=root)
    assert v["state"] == "stale" and "gaps_ledger_missing" in _codes(v)
    gp.write_bytes(gorig)
    assert current()
    # 门报告原始字节变 → stale；恢复 → current
    gate = root / "build-receipt/gates/evidence.json"
    g0 = gate.read_bytes()
    gate.write_bytes(g0 + bytes([10]))
    v = ar.verify(ATT_ID, root=root)
    assert v["state"] == "stale" and "gate_report_changed" in _codes(v)
    gate.write_bytes(g0)
    assert current()
    # 实际输入文件变（receipt 不变）→ V7-43 verify stale → 报告 stale；恢复 → current
    inp = root / "build-receipt/inputs/brief.md"
    i0 = inp.read_bytes()
    inp.write_bytes(i0 + b"x")
    v = ar.verify(ATT_ID, root=root)
    assert v["state"] == "stale" and "source_receipt_stale" in _codes(v)
    inp.write_bytes(i0)
    assert current()
    # 删来源 receipt → stale missing；恢复 → current
    rp.unlink()
    v = ar.verify(ATT_ID, root=root)
    assert v["state"] == "stale" and "source_receipt_missing" in _codes(v)
    rp.write_bytes(rorig)
    assert current()
    r, env = _verify(root)
    assert r.returncode == 0 and env["result"]["state"] == "current" and env["result"]["counts"]["current"] == 2


# --------------------------------------------------------------------------- T11
def test_t11_tampered_report_fields_human_attached_history_digest_invalid(tmp_path: Path) -> None:
    root = _root(tmp_path, "t11")
    p = _report_file(root, ATT_ID)
    orig = p.read_bytes()

    def expect_invalid(mutate, *want: str) -> None:
        d = _load(p)
        out = mutate(d)
        if isinstance(out, dict):
            d = out
        _write_canonical(p, d)
        v = ar.verify(ATT_ID, root=root)
        assert v["state"] == "invalid" and ar.failure_code(v) == "NF-ASR-003", _codes(v)
        codes = _codes(v)
        assert any(w in codes for w in want), codes
        p.write_bytes(orig)
        assert ar.verify(ATT_ID, root=root)["state"] == "current"

    expect_invalid(lambda d: d.__setitem__("human", d["human"] + "（被改）"), "report_digest_mismatch")
    expect_invalid(lambda d: (d.__setitem__("human", d["human"] + "（被改）"), _resign(d))[1], "human_recompute_mismatch")
    expect_invalid(lambda d: (d.__setitem__("known_gaps", []), _resign(d))[1], "report_recompute_mismatch")
    expect_invalid(lambda d: (d["counts"].__setitem__("inputs", 99), _resign(d))[1], "report_recompute_mismatch")
    expect_invalid(lambda d: (d.__setitem__("attached", False), d.__setitem__("attach_policy", "omit"),
                              d.__setitem__("omit_reason", "forged"), _resign(d))[3],
                   "attached_state_mismatch", "omit_reason_mismatch")
    expect_invalid(lambda d: (d.__setitem__("attached", False), _resign(d))[1], "report_schema_invalid")
    expect_invalid(lambda d: d.__setitem__("report_digest", "0" * 64), "report_digest_mismatch")
    expect_invalid(lambda d: (d.__setitem__("id", "asr_" + "1" * 16), _resign(d))[1], "report_id_mismatch")
    expect_invalid(lambda d: (d.__setitem__("audit_certification", True), _resign(d))[1], "report_schema_invalid")
    # 坏 JSON / BOM / 非 canonical 排版均 invalid
    for bad in (b"{not json", b"\xef\xbb\xbf" + orig, json.dumps(_load(p), ensure_ascii=False, indent=2).encode("utf-8") + b"\n"):
        p.write_bytes(bad)
        v = ar.verify(ATT_ID, root=root)
        assert v["state"] == "invalid" and ar.failure_code(v) == "NF-ASR-003"
        assert any(c in _codes(v) for c in ("report_unparseable", "report_not_canonical"))
    p.write_bytes(orig)
    assert ar.verify(ATT_ID, root=root)["state"] == "current"
    # 篡改报告后 attach/omit 拒绝且零写
    d = _load(p)
    d["human"] += "!"
    _write_canonical(p, d)
    tampered = p.read_bytes()
    for fn in (ar.attach, ar.omit):
        with pytest.raises(AppError) as ei:
            fn(ATT_ID, root=root, reason="x")
        assert ei.value.code == "NF-ASR-003"
        assert p.read_bytes() == tampered
    p.write_bytes(orig)
    # 多段历史时改 prev_report_digest 并重签 → invalid（历史链复算失败）
    ar.omit(ATT_ID, root=root, reason="历史链测试", at="2026-12-19T13:30:00Z")
    p2 = _report_file(root, ATT_ID)
    orig2 = p2.read_bytes()
    d = _load(p2)
    assert len(d["attachment_history"]) == 2
    d["attachment_history"][1]["prev_report_digest"] = "0" * 64
    _write_canonical(p2, _resign(d))
    v = ar.verify(ATT_ID, root=root)
    assert v["state"] == "invalid" and "attachment_history_prev_mismatch" in _codes(v)
    p2.write_bytes(orig2)
    assert ar.verify(ATT_ID, root=root)["state"] == "current"


# --------------------------------------------------------------------------- T12
def test_t12_root_mixed_current_invalid_and_filename_mismatch(tmp_path: Path) -> None:
    root = _root(tmp_path, "t12")
    p = _report_file(root, OMT_ID)
    orig = p.read_bytes()
    d = _load(p)
    d["human"] = d["human"] + "（被改）"
    _write_canonical(p, _resign(d))
    res = ar.verify(root=root)
    _validate("verify", res)
    assert res["state"] == "invalid" and res["verified"] is False and ar.failure_code(res) == "NF-ASR-003"
    assert res["counts"] == {"reports": 2, "current": 1, "invalid": 1, "stale": 0, "issues": len(_issues_of(res))}
    assert res["counts"]["issues"] >= 1
    by = {it["id"]: it for it in res["items"]}
    assert by[ATT_ID]["state"] == "current" and by[ATT_ID]["valid"] is True
    assert by[OMT_ID]["state"] == "invalid" and by[OMT_ID]["valid"] is False
    assert "human_recompute_mismatch" in [i["code"] for i in by[OMT_ID]["issues"]]
    assert res["verify_digest"] == digest({k: v for k, v in res.items() if k != "verify_digest"})
    # CLI 信封：混合 root → exit3 + NF-ASR-003 带完整结果
    r, env = _verify(root)
    assert r.returncode == 3 and _err_code(env) == "NF-ASR-003"
    assert env["result"]["state"] == "invalid" and env["result"]["verify_digest"] == res["verify_digest"]
    # list 仍 exit0，invalid 如实标出不静默
    lst = ar.list_reports(root=root)
    _validate("list", lst)
    assert lst["counts"]["invalid"] == 1 and lst["counts"]["current"] == 1
    bad = [x for x in lst["reports"] if x["id"] == OMT_ID][0]
    assert bad["state"] == "invalid" and bad["valid"] is False and "human_recompute_mismatch" in bad["issue_codes"]
    # show invalid → 003，--json 信封带完整结果
    r, env = _show(root, OMT_ID)
    assert r.returncode == 3 and _err_code(env) == "NF-ASR-003"
    s = env["result"]
    _validate("show", s)
    assert s["state"] == "invalid" and s["verified"] is False and s["issues"] and s["human"]
    p.write_bytes(orig)
    assert ar.verify(root=root)["state"] == "current"
    # 文件名与 id 不符 → invalid
    wrong = root / "assembly-reports" / ("asr_" + "0" * 16 + ".json")
    wrong.write_bytes(_report_file(root, ATT_ID).read_bytes())
    v = ar.verify(wrong, root=root)
    assert v["state"] == "invalid" and ar.failure_code(v) == "NF-ASR-003" and "report_filename_mismatch" in _codes(v)
    wrong.unlink()
    # root 中混入坏 JSON 报告 → invalid 计数如实，删后恢复 current
    badfile = root / "assembly-reports" / "asr_bad.json"
    badfile.write_bytes(b"{not json")
    v = ar.verify(root=root)
    assert v["state"] == "invalid" and ar.failure_code(v) == "NF-ASR-003"
    assert v["counts"]["reports"] == 3 and v["counts"]["invalid"] == 1 and "report_unparseable" in _codes(v)
    badfile.unlink()
    assert ar.verify(root=root)["state"] == "current"


# --------------------------------------------------------------------------- T13
def test_t13_cli_errors_codes_human_and_root_placement(tmp_path: Path) -> None:
    root = _root(tmp_path, "t13")
    before = _report_tree(root)
    cases = [
        (["--deliverable", "deliverable:err1", "--at", "not-a-time"], "NF-ASR-001", 1),
        (["--deliverable", "deliverable:err2", "--by", ""], "NF-ASR-001", 1),
        (["--deliverable", "deliverable:err4", "--include", "--omit-reason", "x"], "NF-ASR-001", 1),
    ]
    for extra, code, exitc in cases:
        r, env = _gen(root, *extra)
        assert r.returncode == exitc and _err_code(env) == code, extra
    for kw in (dict(deliverable=""), dict(omit_reason=""), dict(at="bad"), dict(by="x" * 81)):
        with pytest.raises(AppError) as ei:
            ar.generate(RECEIPT_ID, root=root, **kw)
        assert ei.value.code == "NF-ASR-001", kw
    assert _report_tree(root) == before
    r, env = _run("assembly-report", "generate", "brc_" + "0" * 16, "--root", str(root), "--by", BY, "--at", AT)
    assert r.returncode == 2 and _err_code(env) == "NF-ASR-002"
    outside = tmp_path / "outside-receipt.json"
    outside.write_bytes(_receipt_file(root).read_bytes())
    r, env = _run("assembly-report", "generate", str(outside), "--root", str(root), "--by", BY, "--at", AT, "--include")
    assert r.returncode == 1 and _err_code(env) == "NF-ASR-001"
    r, env = _gen(root, "--gaps", "assembly-gaps/nope.json", "--deliverable", "deliverable:err5", "--include")
    assert r.returncode == 2 and _err_code(env) == "NF-ASR-002"
    led = _ledger_empty("gap_bad")
    led["ledger_digest"] = "0" * 64
    _write_canonical(root / "assembly-gaps" / "bad.json", led)
    r, env = _gen(root, "--gaps", "assembly-gaps/bad.json", "--deliverable", "deliverable:err6", "--include")
    assert r.returncode == 3 and _err_code(env) == "NF-ASR-003"
    (root / "assembly-gaps" / "badjson.json").write_bytes(b"{oops")
    r, env = _gen(root, "--gaps", "assembly-gaps/badjson.json", "--deliverable", "deliverable:err7", "--include")
    assert r.returncode == 3 and _err_code(env) == "NF-ASR-003"
    assert _report_tree(root) == before
    unk = "asr_" + "0" * 16
    r, env = _verify(root, unk)
    assert r.returncode == 2 and _err_code(env) == "NF-ASR-002"
    r, env = _attach(root, unk)
    assert r.returncode == 2 and _err_code(env) == "NF-ASR-002"
    with pytest.raises(AppError) as ei:
        ar.show_report(unk, root=root)
    assert ei.value.code == "NF-ASR-002"
    with pytest.raises(AppError) as ei:
        ar.omit(unk, root=root)
    assert ei.value.code == "NF-ASR-002"
    r, env = _attach(root, ATT_ID, "--at", "bad")
    assert r.returncode == 1 and _err_code(env) == "NF-ASR-001"
    with pytest.raises(AppError) as ei:
        ar.omit(ATT_ID, root=root, reason="x" * 301)
    assert ei.value.code == "NF-ASR-001"
    with pytest.raises(AppError) as ei:
        ar.attach(ATT_ID, root=root, at="bad")
    assert ei.value.code == "NF-ASR-001"
    assert _report_tree(root) == before
    # --root 可放在 assembly-report 前或子命令后；--json 可在前或在子命令后
    r = run_cli("--json", "assembly-report", "--root", str(root), "verify")
    env = r.envelope()
    assert r.returncode == 0 and env["result"]["state"] == "current"
    r = run_cli("assembly-report", "verify", ATT_ID, "--root", str(root), "--json")
    env = r.envelope()
    assert r.returncode == 0 and env["result"]["scope"]["kind"] == "report"
    # human 输出与 JSON 同源
    rh = run_cli("assembly-report", "show", ATT_ID, "--root", str(root))
    assert rh.returncode == 0 and "show_digest=" in rh.stdout and ar.DISCLAIMER in rh.stdout
    rh = run_cli("assembly-report", "generate", RECEIPT_ID, "--root", str(root), "--at", "2026-12-19T13:20:00Z",
                 "--by", BY, "--include", "--deliverable", "deliverable:human-cli")
    assert rh.returncode == 0, rh.stderr[:500]
    assert "report_digest=" in rh.stdout and ar.DISCLAIMER in rh.stdout and "report_path=" in rh.stdout
    r, env = _verify(root)
    assert r.returncode == 0 and env["result"]["counts"]["current"] == 3


# --------------------------------------------------------------------------- T14
def test_t14_perf_hygiene_regression_and_fourteen_tests(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path, "t14")
    t0 = time.perf_counter()
    for i in range(2):
        res = ar.generate(RECEIPT_ID, root=root, gaps=GAPS_REL, deliverable="deliverable:perf-" + str(i), by=BY,
                          at="2026-12-19T13:1" + str(i) + ":00Z", include=True)
        rid = res["id"]
        ar.omit(rid, root=root, at="2026-12-19T13:20:00Z", reason="perf omit")
        ar.attach(rid, root=root, at="2026-12-19T13:21:00Z", reason="perf attach")
        v = ar.verify(rid, root=root)
        assert v["state"] == "current"
    v = ar.verify(root=root)
    assert v["counts"]["reports"] == 4 and v["state"] == "current"
    elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_50_e2e.elapsed.max", budget_ms=20000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    # 新写/改的文本文件：无 BOM、无 CR、LF 结尾
    rels = ["app/cli/nf_app/assembly_report.py", "app/cli/nf_app/commands/assembly_report_cmd.py",
            "app/tests/test_v7_50_e2e.py", "app/docs/CLI.md",
            ".nf-logs/plans/2026-12-15_V7-50_ASSEMBLY_EXPLANATION_REPORT_TOP_BENCHMARK.md"]
    for rel in rels:
        data = (REPO / rel).read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data, rel
        assert data.endswith(bytes([10])), rel
    for p in list(SCHEMA_ROOT.glob("*.json")) + [FX / "examples.json"] + [q for q in ROOT_FX.rglob("*") if q.is_file()]:
        data = p.read_bytes()
        assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data, p
        rel = p.relative_to(ROOT_FX).as_posix() if ROOT_FX in p.parents else p.name
        if p == FX / "examples.json" or rel.startswith("assembly-"):
            assert data.endswith(bytes([10])), p
    # 回归：V7-43 生产证明与 V7-49 证据快照 fixture 仍通过各自校验
    vr = brc.verify(str(_receipt_file(root)), root=str(root))
    assert vr["state"] == "current" and vr["verified"] is True
    es_root = REPO / "app" / "fixtures" / "evidence_snapshot" / "root"
    ss = es.show_snapshot("evs_7b85ed8bb065941f", root=es_root)
    assert ss["state"] == "valid" and ss["verified"] is True
    # 本文件恰好 14 道 test_
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(names) == 14 and len(set(names)) == 14
    assert "MCP/Studio 如实未做" in CLI_DOC.read_text(encoding="utf-8")
    perf_gate.enforce(perf_results)

