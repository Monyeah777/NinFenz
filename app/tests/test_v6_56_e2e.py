"""V6-56 人工确认点（恒真）S1–S5 e2e（nf-human-confirmation/1 · batch · operation · list · verify · gate · gate-action）。

覆盖 14 道：
1 schema/valid+invalid fixtures/EXPECTED/registry/consent/docs/error codes/Studio 静态；
2 无身份/机器身份/空 reason/无 digest/缺 confirm 拒且零写；
3 合法单条具名人类确认：confirmation_digest 可复算、show/verify/list 可读、同内容幂等；
4 恒真门：无确认 AI-origin→blocked，accepted=true/旧 acceptance 不能绕过，错 kind/id/digest 不匹配，未知来源 fail-closed；
5 确认后 gate allow（export/deliver/mark-reviewed 同结论），gate-apply 放行写回执，幂等，重复动作/不同动作区分；
6 非 AI（显式 ai_origin=false）免确认给理由、mixed 部分缺失只报 AI 项；
7 批量缺项/多项/重复/仅计数/一键全选→NF-HC-020/021 零写；部分已确认状态清楚；
8 批量逐项显式列全→每项一条具名 human 确认 + 批次记录，可复算，幂等，旧批次保留；
9 可追到人：show/list/verify 含 human id/name/role/at/reason/method/batch_id；过滤；digest 可复算；
10 tamper fail：记录被改→verify ok=false/show 040/list invalid/gate blocked/gate-apply 零写/重复 confirm 拒覆盖；
11 不可静默标已审：mark-reviewed blocked 零写；确认后 allow 才写回执；
12 legacy V6-53 已复核 task-confirmation 可参与 gate；机器 legacy/未确认不通过；旧 V6-46 accepted=true 不构成确认（旧语义不改）；
13 CLI 全流程（--json 与非 --json 人读；confirm/batch/show/verify/list/gate/gate-apply；错误退出码）；
14 性能（大 batch/多 subject gate）、权限矩阵/consent/MCP capability tools、回归旧 V6-46/53 语义。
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
AT = "2026-12-18T05:58:00+08:00"
AT2 = "2026-12-18T05:59:00+08:00"
D1 = "a" * 64
D2 = "b" * 64
D3 = "c" * 64
D4 = "d" * 64
NEW_SCHEMAS = ["nf-human-confirmation", "nf-human-confirmation-batch", "nf-human-confirm-operation",
               "nf-human-confirmation-list", "nf-human-confirm-verify", "nf-human-gate", "nf-human-gate-action"]
READ_OPS = ["human-gate", "human-confirm-show", "human-confirm-list", "human-confirm-verify"]
WRITE_OPS = ["human-confirm", "human-confirm-batch", "human-gate-apply"]
OPS = READ_OPS + WRITE_OPS
HC_CODES = ["NF-HC-001", "NF-HC-002", "NF-HC-003", "NF-HC-004", "NF-HC-005", "NF-HC-020", "NF-HC-021",
            "NF-HC-030", "NF-HC-040", "NF-HC-041", "NF-HC-051", "NF-HC-060"]
ALICE = {"id": "human:alice", "kind": "human", "name": "Alice", "role": "editor"}
BOB = {"id": "human:bob", "kind": "human", "name": "Bob", "role": "approver"}


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[(list(e.absolute_path), e.message) for e in errs][:6]}"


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
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"), str(env.get("result"))[:800])
    return env["result"]


def _err(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and isinstance(env.get("error"), dict), (op, env)
    e = env["error"]
    assert e.get("code") and e.get("message") and e.get("fix"), (op, e)
    if code is not None:
        assert e["code"] == code, (op, code, e)
    return env


def _root(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    return root


def _confirm_req(root: Path, subject=None, principal=None, reason="reviewed against source", at=AT, **kw) -> dict:
    req = {"root": str(root),
           "subject": subject if subject is not None else {"kind": "candidate", "id": "cd_v656", "digest": D1, "path": "drafts/article.md"},
           "principal": principal if principal is not None else dict(ALICE), "reason": reason, "confirm": True, "at": at}
    req.update(kw)
    return req


def _no_write(root: Path, *names: str) -> None:
    for n in names:
        assert not (root / n).exists(), f"被拒操作不应写盘：{n}"


def _conf_files(root: Path):
    d = root / "human-confirmations"
    return sorted(d.glob("*.json")) if d.is_dir() else []


def _legacy_task_root(root: Path, status: str = "confirmed", by: str = "王工") -> tuple[str, str]:
    rid = "otr_" + "1" * 16
    (root / "task-results").mkdir(parents=True, exist_ok=True)
    rec = {"schema": "nf-task-result/1", "id": rid, "result_digest": D1, "status": status,
           "human_confirm": None}
    conf = {"schema": "nf-task-confirmation/1", "result_id": rid, "result_digest": D1,
            "package_id": "otp_" + "2" * 16, "package_digest": D4, "confirmed_by": by, "at": AT,
            "reason": "legacy human confirmation"}
    cd = _dg(conf)
    conf["confirm_digest"] = cd
    if status == "confirmed":
        rec["human_confirm"] = {"confirmed_by": by, "at": AT, "reason": conf["reason"], "confirm_digest": cd}
    (root / "task-results" / f"{rid}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    if status == "confirmed":
        (root / "task-confirmations").mkdir(parents=True, exist_ok=True)
        (root / "task-confirmations" / f"{rid}.json").write_text(json.dumps(conf, ensure_ascii=False), encoding="utf-8")
    return rid, D1


# ---------------------------------------------------------------- 1

def test_01_schema_fixtures_registry_docs_errors_studio_static():
    stems = sorted(p.name[: -len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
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
    for code in HC_CODES:
        assert code in codes, code
        c = codes[code]
        assert c["message"] and c["fix"] and c["exit"] in (1, 2, 3), c
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py"):
        p = subprocess.run(["python", "-X", "utf8", str(REPO / script), "--check"], cwd=str(REPO),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert p.returncode == 0, p.stdout + p.stderr
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    assert len(reg["entries"]) == 862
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
        assert tools[op]["side_effect"] == ("fs_write" if op in WRITE_OPS else "none")
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtext = json.dumps(mcp, ensure_ascii=False)
    for op in OPS:
        assert op in mtext, op
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    for op in OPS:
        assert op in cli_doc, op
    assert "## 52. " in cli_doc and "nf human-confirm" in cli_doc and "V6-56 人工确认点（恒真）" in cli_doc
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "nf-human-confirmation/1" in contract and "5.66 V6-56 人工确认点（恒真）" in contract
    # Studio 静态面（WinUI 构建 / UI smoke / 屏幕读屏器未跑，仅静态断言）
    win = REPO / "app" / "windows" / "src" / "NFStudio.App"
    svc = (win.parent / "NFStudio.App.Core" / "HumanConfirmationService.cs").read_text(encoding="utf-8")
    xaml = (win / "Pages" / "HumanConfirmPage.xaml").read_text(encoding="utf-8")
    pcs = (win / "Pages" / "HumanConfirmPage.xaml.cs").read_text(encoding="utf-8")
    for token in ["human-confirm", "human-confirm-batch", "human-confirm-show", "human-confirm-list",
                  "human-confirm-verify", "human-gate", "human-gate-apply", "Confirm(", "Batch(", "Gate(", "GateApply(", "List("]:
        assert token in svc, token
    both = xaml + pcs
    for token in ["HumanConfirmPage", "SingleSubjectKindBox", "SingleSubjectIdBox", "SingleDigestBox",
                  "PrincipalIdBox", "PrincipalNameBox", "PrincipalRoleBox", "ReasonBox", "ConfirmCheck",
                  "ConfirmButton", "BatchSubjectsBox", "BatchDigestsBox", "BatchButton", "GateActionBox",
                  "GateButton", "GateApplyButton", "GateDecisionText", "BatchStatusList", "ConfirmationsList",
                  "HelpButton", "ErrorText", "FailureReasonText", "OnPageKeyDown", "AccessKey",
                  "AutomationProperties.Name", "AutomationProperties.LiveSetting", "缺项", "已确认", "待确认", "阻断"]:
        assert token in both, token
    for token in ["OnConfirm", "OnBatch", "OnGate", "OnGateApply", "OnHelp", "VirtualKey.Escape", "VirtualKey.Enter"]:
        assert token in pcs, token
    mw = (win / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    apps = (win / "AppServices.cs").read_text(encoding="utf-8")
    assert 'x:Name="HumanConfirmNav"' in mw and "OnHumanConfirm" in mwcs and "HumanConfirmPage" in mwcs
    assert "HumanConfirmationService" in apps and "HumanConfirm" in apps


# ---------------------------------------------------------------- 2

def test_02_reject_no_identity_machine_empty_reason_no_digest_zero_write(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    # 非 human kind
    _err(core, "human-confirm", _confirm_req(root, principal={**ALICE, "kind": "model", "id": "model:gpt", "name": "GPT"}), "NF-HC-002")
    # human kind 但是机器 id / 机器 name
    _err(core, "human-confirm", _confirm_req(root, principal={**ALICE, "id": "ai"}), "NF-HC-002")
    _err(core, "human-confirm", _confirm_req(root, principal={**ALICE, "name": "system"}), "NF-HC-002")
    # 无身份 / 缺 name
    _err(core, "human-confirm", _confirm_req(root, principal={}), "NF-HC-002")
    _err(core, "human-confirm", _confirm_req(root, principal={**ALICE, "name": ""}), "NF-HC-002")
    # 空 reason / 缺 confirm
    _err(core, "human-confirm", _confirm_req(root, reason=""), "NF-HC-003")
    _err(core, "human-confirm", _confirm_req(root, reason="   "), "NF-HC-003")
    req = _confirm_req(root); req.pop("confirm")
    _err(core, "human-confirm", req, "NF-HC-003")
    req = _confirm_req(root); req["confirm"] = False
    _err(core, "human-confirm", req, "NF-HC-003")
    # 无 digest / 非 hex
    s = {"kind": "candidate", "id": "cd_v656"}
    _err(core, "human-confirm", _confirm_req(root, subject=s), "NF-HC-004")
    _err(core, "human-confirm", _confirm_req(root, subject={**s, "digest": "abc"}), "NF-HC-004")
    _err(core, "human-confirm", _confirm_req(root, subject={**s, "digest": "A" * 64}), "NF-HC-004")
    _err(core, "human-confirm", _confirm_req(root, subject={"kind": "", "id": "x", "digest": D1}), "NF-HC-004")
    _err(core, "human-confirm", _confirm_req(root, subject={"kind": "candidate", "id": "", "digest": D1}), "NF-HC-004")
    # 请求结构
    _err(core, "human-confirm", {"root": str(root)}, "NF-HC-003")
    _err(core, "human-confirm", {"subject": {}, "principal": ALICE, "confirm": True, "reason": "x"}, "NF-HC-001")
    # 机器身份也不能通过 batch
    batch = {"root": str(root), "subjects": [{"kind": "candidate", "id": "cd_1", "digest": D1}], "subject_digests": [D1],
             "principal": {**ALICE, "id": "agent:v1", "kind": "human"}, "reason": "x", "confirm": True}
    _err(core, "human-confirm-batch", batch, "NF-HC-002")
    # 零写
    _no_write(root, "human-confirmations", "human-confirmation-batches", "human-gate-actions")
    li = _ok(core, "human-confirm-list", {"root": str(root)})
    _js("nf-human-confirmation-list", li)
    assert li["count"] == 0 and li["invalid_count"] == 0 and li["ok"] is True
    # 缺 confirm 的记录不出现在 store；直接 verify 不存在→ok=false
    vr = _ok(core, "human-confirm-verify", {"root": str(root), "confirmation_id": "hc_" + "0" * 16})
    _js("nf-human-confirm-verify", vr)
    assert vr["ok"] is False and any(i["code"] == "NF-HC-005" for i in vr["issues"])


# ---------------------------------------------------------------- 3

def test_03_valid_single_confirmation_recomputable_idempotent_old_kept(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    res = _ok(core, "human-confirm", _confirm_req(root))
    _js("nf-human-confirm-operation", res)
    assert res["action"] == "confirm" and res["already"] is False and res["changed"] is True and res["count"] == 1
    cid = res["confirmation_ids"][0]
    assert cid.startswith("hc_") and len(cid) == 19
    path = root / res["confirmation_paths"][0]
    assert path.is_file()
    rec = json.loads(path.read_text(encoding="utf-8"))
    _js("nf-human-confirmation", rec)
    assert rec["subject"] == {"kind": "candidate", "id": "cd_v656", "digest": D1, "path": "drafts/article.md"}
    assert rec["principal"] == ALICE and rec["confirmed_by"] == "human:alice"
    assert rec["reason"] == "reviewed against source" and rec["at"] == AT and rec["method"] == "single"
    assert rec["batch_id"] is None and rec["subject_digest"] == D1
    body = {k: v for k, v in rec.items() if k not in ("id", "confirmation_digest")}
    d = _dg(body)
    assert rec["confirmation_digest"] == d and rec["id"] == "hc_" + d[:16] and cid == rec["id"]
    # show / verify / list
    shown = _ok(core, "human-confirm-show", {"root": str(root), "confirmation_id": cid})
    assert shown == rec
    _js("nf-human-confirmation", shown)
    vr = _ok(core, "human-confirm-verify", {"root": str(root), "confirmation_id": cid})
    _js("nf-human-confirm-verify", vr)
    assert vr["ok"] is True and vr["recomputed_digest"] == d and vr["issues"] == []
    li = _ok(core, "human-confirm-list", {"root": str(root)})
    _js("nf-human-confirmation-list", li)
    assert li["count"] == 1 and li["invalid_count"] == 0 and li["ok"] is True
    assert li["confirmations"][0]["principal"] == ALICE and li["confirmations"][0]["id"] == cid
    # 同内容幂等：不重写
    before = path.read_bytes()
    res2 = _ok(core, "human-confirm", _confirm_req(root))
    _js("nf-human-confirm-operation", res2)
    assert res2["already"] is True and res2["changed"] is False and res2["confirmation_ids"] == [cid]
    assert path.read_bytes() == before and len(_conf_files(root)) == 1
    # 同 subject 另一 human/原因 → 新记录，旧记录保留
    res3 = _ok(core, "human-confirm", _confirm_req(root, principal=dict(BOB), reason="second independent review", at=AT2))
    assert res3["confirmation_ids"][0] != cid and res3["already"] is False
    assert path.is_file() and len(_conf_files(root)) == 2
    li = _ok(core, "human-confirm-list", {"root": str(root)})
    assert li["count"] == 2 and li["ok"] is True
    # single 不接受 batch 字段
    _err(core, "human-confirm", _confirm_req(root, batch_id="hcb_" + "1" * 16), "NF-HC-001")
    _err(core, "human-confirm", _confirm_req(root, method="batch"), "NF-HC-001")
    # 未知 confirmation id / 非法 id
    _err(core, "human-confirm-show", {"root": str(root), "confirmation_id": "hc_" + "f" * 16}, "NF-HC-005")
    _err(core, "human-confirm-show", {"root": str(root), "confirmation_id": "bad"}, "NF-HC-001")


# ---------------------------------------------------------------- 4

def test_04_gate_blocks_ai_without_confirmation_accepted_true_cannot_bypass(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    # 旧 V6-46 风格的 accepted=true / acceptance 文件与 batch：不是人工确认凭证，不能绕过
    (root / "candidates" / "batches").mkdir(parents=True)
    (root / "candidates" / "acceptances").mkdir(parents=True)
    (root / "candidates" / "batches" / "batch-1.json").write_text(json.dumps({
        "schema": "nf-candidate-batch/1", "batch_id": "batch-1",
        "items": [{"id": "cd_old", "status": "accepted", "accepted": True, "accepted_by": "alice",
                   "acceptance_id": "ca_1", "output": {"text": "AI generated body"}}]}), encoding="utf-8")
    (root / "candidates" / "acceptances" / "cd_old.json").write_text(json.dumps({
        "schema": "nf-candidate-acceptance/1", "acceptance_id": "ca_1", "candidate_id": "cd_old",
        "accepted": True, "by": "alice", "accepted_by": "alice"}), encoding="utf-8")
    subj = {"kind": "candidate", "id": "cd_old", "digest": D1}
    for action in ("export", "deliver", "mark-reviewed"):
        g = _ok(core, "human-gate", {"root": str(root), "action": action, "subject": subj})
        _js("nf-human-gate", g)
        assert g["decision"] == "blocked" and g["blocked"] is True and g["allowed"] is False
        assert g["subjects"][0]["state"] == "missing" and g["subjects"][0]["required"] is True
        assert g["subjects"][0]["ai_origin"] is True and g["subjects"][0]["origin_reason"] == "known_ai_kind"
        assert g["subjects"][0]["confirmations"] == [] and g["subjects"][0]["confirmation_id"] is None
        assert g["missing"] == [{"subject": subj, "reason": "no_matching_human_confirmation"}]
        assert "no_matching_human_confirmation" in g["reasons"]
        body = {k: v for k, v in g.items() if k != "gate_digest"}
        assert g["gate_digest"] == _dg(body)
    # 稳定确定性
    g1 = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": subj})
    g2 = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": subj})
    assert g1["gate_digest"] == g2["gate_digest"]
    # gate-apply 在 blocked 时 NF-HC-030 exit 3 零写
    env = _err(core, "human-gate-apply", {"root": str(root), "action": "deliver", "subject": subj,
                                           "reason": "try deliver", "confirm": True, "by": "human:alice", "at": AT}, "NF-HC-030")
    assert "cd_old" in env["error"]["message"] and "accepted" in env["error"]["message"]
    _no_write(root, "human-gate-actions")
    # 错 digest：确认了 D1 但 gate 查 D2 → 必须 blocked（不能张冠李戴）
    _ok(core, "human-confirm", _confirm_req(root, subject={"kind": "candidate", "id": "cd_old", "digest": D1}))
    g = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": {"kind": "candidate", "id": "cd_old", "digest": D2}})
    assert g["decision"] == "blocked" and g["subjects"][0]["state"] == "missing"
    # 错 kind：同 id/digest 但 kind 不同 → blocked
    g = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": {"kind": "deliverable", "id": "cd_old", "digest": D1}})
    assert g["decision"] == "blocked" and g["subjects"][0]["state"] == "missing"
    # 未知来源默认 fail-closed → blocked（ai_origin 未显式给）
    g = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": {"kind": "mystery-object", "id": "m1", "digest": D1}})
    assert g["decision"] == "blocked" and g["subjects"][0]["ai_origin"] is True
    assert g["subjects"][0]["origin_reason"] == "origin_unknown_fail_closed"
    # 已知 AI kind local-run / task-result / ai-action 也须确认
    for k in ("local-run", "task-result", "ai-action", "ai-output", "ai-proposal"):
        g = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": {"kind": k, "id": "x1", "digest": D3}})
        assert g["decision"] == "blocked" and g["subjects"][0]["required"] is True, k
    # 无 subject / 非法 action
    _err(core, "human-gate", {"root": str(root), "action": "export"}, "NF-HC-004")
    _err(core, "human-gate", {"root": str(root), "action": "publish", "subject": subj}, "NF-HC-001")
    _err(core, "human-gate", {"root": str(root), "action": "export", "subject": {"kind": "candidate", "id": "x"}}, "NF-HC-004")


# ---------------------------------------------------------------- 5

def test_05_confirmed_gate_allows_apply_writes_receipt_and_idempotent(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    subj = {"kind": "candidate", "id": "cd_v656", "digest": D1}
    c = _ok(core, "human-confirm", _confirm_req(root, subject=subj))
    cid = c["confirmation_ids"][0]
    for action in ("export", "deliver", "mark-reviewed"):
        g = _ok(core, "human-gate", {"root": str(root), "action": action, "subject": subj})
        _js("nf-human-gate", g)
        assert g["decision"] == "allow" and g["allowed"] is True and g["blocked"] is False and g["missing"] == []
        s = g["subjects"][0]
        assert s["state"] == "confirmed" and s["reason"] == "human_confirmed" and s["ai_origin"] is True
        assert s["confirmation_id"] == cid
        conf = s["confirmations"][0]
        assert conf["confirmation_id"] == cid and conf["principal"] == ALICE
        assert conf["at"] == AT and conf["reason"] == "reviewed against source" and conf["method"] == "single"
        assert len(conf["confirmation_digest"]) == 64
    # gate-apply 缺 confirm / 空 reason 拒
    _err(core, "human-gate-apply", {"root": str(root), "action": "deliver", "subject": subj, "reason": "x"}, "NF-HC-003")
    e = _err(core, "human-gate-apply", {"root": str(root), "action": "deliver", "subject": subj, "reason": " ", "confirm": True}, "NF-HC-003")
    _no_write(root, "human-gate-actions")
    req = {"root": str(root), "action": "deliver", "subject": subj, "reason": "deliver confirmed output",
           "confirm": True, "by": "human:alice", "at": AT}
    rec = _ok(core, "human-gate-apply", req)
    _js("nf-human-gate-action", rec)
    assert rec["action"] == "deliver" and rec["already"] is False and rec["by"] == "human:alice" and rec["at"] == AT
    assert rec["subjects"] == [subj] and rec["id"].startswith("hga_") and rec["id"] == "hga_" + rec["action_digest"][:16]
    body = {k: v for k, v in rec.items() if k not in ("id", "already", "action_digest")}
    assert rec["action_digest"] == _dg(body)
    assert rec["confirmations"][0]["confirmation_id"] == cid and rec["confirmations"][0]["non_ai"] is False
    p = root / "human-gate-actions" / f"{rec['id']}.json"
    assert p.is_file()
    stored = json.loads(p.read_text(encoding="utf-8"))
    _js("nf-human-gate-action", stored)
    assert stored["already"] is False and stored["action_digest"] == rec["action_digest"]
    # 幂等：同内容 already=true 同 id
    rec2 = _ok(core, "human-gate-apply", req)
    assert rec2["already"] is True and rec2["id"] == rec["id"] and rec2["action_digest"] == rec["action_digest"]
    assert len(list((root / "human-gate-actions").glob("*.json"))) == 1
    # 不同 action → 不同回执；两者并存
    rec3 = _ok(core, "human-gate-apply", {**req, "action": "mark-reviewed", "reason": "mark reviewed after human confirmation"})
    assert rec3["id"] != rec["id"] and rec3["action"] == "mark-reviewed"
    assert len(list((root / "human-gate-actions").glob("*.json"))) == 2
    rec4 = _ok(core, "human-gate-apply", {**req, "action": "export"})
    assert rec4["action"] == "export" and len(list((root / "human-gate-actions").glob("*.json"))) == 3


# ---------------------------------------------------------------- 6

def test_06_non_ai_bypass_with_reason_and_mixed(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    non = {"kind": "artifact", "id": "doc_handwritten", "digest": D4, "ai_origin": False}
    g = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": non})
    _js("nf-human-gate", g)
    assert g["decision"] == "allow" and g["allowed"] is True and g["blocked"] is False
    s = g["subjects"][0]
    assert s["ai_origin"] is False and s["required"] is False and s["state"] == "non_ai"
    assert s["reason"] == "non_ai_no_confirmation_required" and s["confirmations"] == []
    assert g["summary"]["non_ai"] == 1 and g["summary"]["ai_origin"] == 0
    assert _conf_files(root) == []
    # non-AI gate-apply 免确认可放行，回执记录 non_ai=true
    rec = _ok(core, "human-gate-apply", {"root": str(root), "action": "mark-reviewed", "subject": non,
                                          "reason": "manual document reviewed", "confirm": True, "at": AT})
    _js("nf-human-gate-action", rec)
    assert rec["confirmations"][0]["non_ai"] is True and rec["confirmations"][0]["confirmation_id"] is None
    # mixed：一个 non-AI + 一个 AI 未确认 → blocked，missing 只列 AI 项，summary 清楚
    ai = {"kind": "candidate", "id": "cd_ai", "digest": D1}
    g = _ok(core, "human-gate", {"root": str(root), "action": "deliver", "subjects": [non, ai]})
    _js("nf-human-gate", g)
    assert g["decision"] == "blocked"
    assert g["summary"] == {"total": 2, "ai_origin": 1, "confirmed": 0, "missing": 1, "non_ai": 1, "invalid": 0, "tampered_records": 0}
    assert [m["subject"]["id"] for m in g["missing"]] == ["cd_ai"]
    assert [x["state"] for x in g["subjects"]] == ["non_ai", "missing"]
    # 显式 AI-origin 的非已知 kind
    g = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": {"kind": "artifact", "id": "a1", "digest": D1, "ai_origin": True}})
    assert g["decision"] == "blocked" and g["subjects"][0]["origin_reason"] == "explicit_ai_origin"
    # ai_origin 类型错
    _err(core, "human-gate", {"root": str(root), "action": "export", "subject": {"kind": "artifact", "id": "a1", "digest": D1, "ai_origin": "yes"}}, "NF-HC-001")
    # 从 path 推导 digest（文件存在 root 内）
    (root / "drafts").mkdir()
    data = "手工写的内容".encode("utf-8")
    (root / "drafts" / "manual.md").write_bytes(data)
    g = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": {"kind": "artifact", "id": "manual", "path": "drafts/manual.md", "ai_origin": False}})
    assert g["subjects"][0]["subject"]["digest"] == hashlib.sha256(data).hexdigest() and g["decision"] == "allow"


# ---------------------------------------------------------------- 7

def test_07_batch_missing_or_count_only_rejected_partial_state_clearly_blocked(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    subs = [{"kind": "candidate", "id": f"cd_{i}", "digest": d} for i, d in enumerate((D1, D2, D3), 1)]
    base = {"root": str(root), "subjects": subs, "subject_digests": [D1, D2, D3], "principal": dict(ALICE),
            "reason": "batch review", "confirm": True, "at": AT}
    # 缺一项 digest → missing 拒绝并点名缺项，零写（整批不部分写入）
    e = _err(core, "human-confirm-batch", {**base, "subject_digests": [D1, D2]}, "NF-HC-020")
    assert D3 in e["error"]["message"]
    _no_write(root, "human-confirmations", "human-confirmation-batches")
    # 多项 / 重复 / 空 / 缺 subject_digests / 缺 subjects
    _err(core, "human-confirm-batch", {**base, "subject_digests": [D1, D2, D3, D4]}, "NF-HC-020")
    _err(core, "human-confirm-batch", {**base, "subject_digests": [D1, D2, D3, D1]}, "NF-HC-020")
    _err(core, "human-confirm-batch", {**base, "subject_digests": []}, "NF-HC-020")
    _err(core, "human-confirm-batch", {**base, "subject_digests": ["abc"]}, "NF-HC-020")
    req = dict(base); req.pop("subject_digests")
    _err(core, "human-confirm-batch", req, "NF-HC-020")
    req = dict(base); req.pop("subjects")
    _err(core, "human-confirm-batch", req, "NF-HC-020")
    _err(core, "human-confirm-batch", {**base, "subjects": []}, "NF-HC-020")
    # 仅计数 / 一次点击 / 默认全选字段明确拒
    for field, val in (("count", 3), ("confirmed_count", 3), ("selected_count", 3), ("click_count", 1),
                       ("confirm_all", True), ("select_all", True), ("default_all", True),
                       ("approve_all", True), ("auto_confirm", True), ("one_click", True)):
        e = _err(core, "human-confirm-batch", {**base, field: val}, "NF-HC-021")
        assert field in e["error"]["message"]
        _err(core, "human-confirm-batch", {"root": str(root), field: (3 if isinstance(val, int) else val), "principal": dict(ALICE), "reason": "x", "confirm": True}, "NF-HC-021")
    _no_write(root, "human-confirmations", "human-confirmation-batches")
    # 空 reason / 缺 confirm 同 batch
    _err(core, "human-confirm-batch", {**base, "reason": ""}, "NF-HC-003")
    r = dict(base); r.pop("confirm")
    _err(core, "human-confirm-batch", r, "NF-HC-003")
    _no_write(root, "human-confirmations", "human-confirmation-batches")
    # 部分状态清楚：只确认第 1 项 → gate 三项：confirmed/missing/missing；missing 仅 2/3
    _ok(core, "human-confirm", _confirm_req(root, subject=subs[0]))
    g = _ok(core, "human-gate", {"root": str(root), "action": "deliver", "subjects": subs})
    _js("nf-human-gate", g)
    assert g["decision"] == "blocked"
    assert [s["state"] for s in g["subjects"]] == ["confirmed", "missing", "missing"]
    assert [m["subject"]["id"] for m in g["missing"]] == ["cd_2", "cd_3"]
    assert g["summary"] == {"total": 3, "ai_origin": 3, "confirmed": 1, "missing": 2, "non_ai": 0, "invalid": 0, "tampered_records": 0}
    assert g["subjects"][0]["confirmations"][0]["principal"] == ALICE
    # 此时按全部 3 项提交缺 D2 的 batch 依然拒绝，且不会把第 2/3 项写入
    _err(core, "human-confirm-batch", {**base, "subject_digests": [D2]}, "NF-HC-020")
    assert len(_conf_files(root)) == 1


# ---------------------------------------------------------------- 8

def test_08_batch_all_explicit_writes_per_item_confirmation_and_batch_record(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    subs = [{"kind": "candidate", "id": f"cd_b{i}", "digest": d} for i, d in enumerate((D1, D2, D3), 1)]
    # digest 列表顺序故意与 subjects 不同：集合一一对应即可，每项绑定自己的 digest
    req = {"root": str(root), "subjects": subs, "subject_digests": [D3, D1, D2], "principal": dict(BOB),
           "reason": "all three reviewed explicitly", "confirm": True, "at": AT}
    res = _ok(core, "human-confirm-batch", req)
    _js("nf-human-confirm-operation", res)
    assert res["action"] == "batch" and res["method"] == "batch" and res["count"] == 3
    assert res["already"] is False and res["changed"] is True and res["batch_id"].startswith("hcb_")
    assert len(res["confirmation_ids"]) == 3 and len(set(res["confirmation_ids"])) == 3
    assert sorted(res["subject_digests"]) == sorted([D1, D2, D3])
    # 每项一条记录，method=batch，同 batch，具名 human，各绑自己的 subject digest
    for cid, spath, subj in zip(res["confirmation_ids"], res["confirmation_paths"], res["subjects"]):
        rec = json.loads((root / spath).read_text(encoding="utf-8"))
        _js("nf-human-confirmation", rec)
        assert rec["id"] == cid and rec["method"] == "batch" and rec["batch_id"] == res["batch_id"]
        assert rec["principal"] == BOB and rec["confirmed_by"] == "human:bob" and rec["subject"]["digest"] == subj["digest"]
        assert rec["subject"] == subj and rec["reason"] == "all three reviewed explicitly" and rec["at"] == AT
        d = _dg({k: v for k, v in rec.items() if k not in ("id", "confirmation_digest")})
        assert rec["confirmation_digest"] == d and cid == "hc_" + d[:16]
        vr = _ok(core, "human-confirm-verify", {"root": str(root), "confirmation_id": cid})
        assert vr["ok"] is True
    # 批次记录
    bpath = root / res["batch_path"]
    batch = json.loads(bpath.read_text(encoding="utf-8"))
    _js("nf-human-confirmation-batch", batch)
    assert batch["batch_id"] == res["batch_id"] and batch["principal"] == BOB
    assert batch["confirmation_ids"] == res["confirmation_ids"]
    assert sorted(batch["subject_digests"]) == sorted([D1, D2, D3])
    bd = _dg({k: v for k, v in batch.items() if k not in ("batch_id", "confirmation_ids", "batch_digest")})
    assert batch["batch_digest"] == bd and batch["batch_id"] == "hcb_" + bd[:16] and res["batch_digest"] == bd
    # gate 全部 allow，且可追到 Bob/approver
    g = _ok(core, "human-gate", {"root": str(root), "action": "deliver", "subjects": subs})
    _js("nf-human-gate", g)
    assert g["decision"] == "allow" and g["summary"]["confirmed"] == 3 and g["missing"] == []
    for s, subj in zip(g["subjects"], subs):
        assert s["subject"]["digest"] == subj["digest"] and s["state"] == "confirmed"
        c = s["confirmations"][0]
        assert c["principal"]["id"] == "human:bob" and c["principal"]["role"] == "approver" and c["method"] == "batch"
        assert c["batch_id"] == res["batch_id"]
    # 幂等：同一个 batch 再提交 already=true，不新增文件
    res2 = _ok(core, "human-confirm-batch", req)
    assert res2["already"] is True and res2["changed"] is False and res2["batch_id"] == res["batch_id"]
    assert len(_conf_files(root)) == 3 and len(list((root / "human-confirmation-batches").glob("*.json"))) == 1
    # 不同 at → 新 batch_id，旧确认/旧批次保留
    res3 = _ok(core, "human-confirm-batch", {**req, "at": AT2})
    assert res3["batch_id"] != res["batch_id"] and res3["already"] is False
    assert bpath.is_file() and (root / "human-confirmation-batches" / f"{res3['batch_id']}.json").is_file()
    assert len(_conf_files(root)) == 6
    li = _ok(core, "human-confirm-list", {"root": str(root)})
    assert li["count"] == 6 and len(li["batches"]) == 2 and li["ok"] is True and li["invalid_count"] == 0


# ---------------------------------------------------------------- 9

def test_09_traceable_to_human_show_list_verify_filters_and_digests(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    r1 = _ok(core, "human-confirm", _confirm_req(root, subject={"kind": "candidate", "id": "cd_t1", "digest": D1}))
    r2 = _ok(core, "human-confirm", _confirm_req(root, subject={"kind": "deliverable", "id": "dlv_t2", "digest": D2},
                                                  principal=dict(BOB), reason="Bob approved deliverable", at=AT2))
    r3 = _ok(core, "human-confirm-batch", {"root": str(root), "subjects": [{"kind": "candidate", "id": "cd_t3", "digest": D3}],
                                             "subject_digests": [D3], "principal": dict(ALICE), "reason": "batch one", "confirm": True, "at": AT})
    c1, c2, c3 = r1["confirmation_ids"][0], r2["confirmation_ids"][0], r3["confirmation_ids"][0]
    # show 可追到人
    for cid, pr, subj, at, reason, method in (
            (c1, ALICE, {"kind": "candidate", "id": "cd_t1", "digest": D1}, AT, "reviewed against source", "single"),
            (c2, BOB, {"kind": "deliverable", "id": "dlv_t2", "digest": D2}, AT2, "Bob approved deliverable", "single"),
            (c3, ALICE, {"kind": "candidate", "id": "cd_t3", "digest": D3}, AT, "batch one", "batch")):
        rec = _ok(core, "human-confirm-show", {"root": str(root), "confirmation_id": cid})
        assert rec["principal"] == pr and rec["confirmed_by"] == pr["id"] and rec["principal"]["name"] and rec["principal"]["role"]
        assert rec["at"] == at and rec["reason"] == reason and rec["method"] == method and rec["subject"] == subj
        vr = _ok(core, "human-confirm-verify", {"root": str(root), "confirmation_id": cid})
        _js("nf-human-confirm-verify", vr)
        assert vr["ok"] is True and vr["recomputed_digest"] == rec["confirmation_digest"] and vr["principal"] == pr
        assert vr["at"] == at and vr["reason"] == reason and vr["subject"] == subj
        assert vr["verify_digest"] == _dg({k: v for k, v in vr.items() if k != "verify_digest"})
    # list 过滤
    li = _ok(core, "human-confirm-list", {"root": str(root), "principal_id": "human:alice"})
    assert {c["id"] for c in li["confirmations"]} == {c1, c3} and li["count"] == 2
    li = _ok(core, "human-confirm-list", {"root": str(root), "principal_id": "human:bob"})
    assert [c["id"] for c in li["confirmations"]] == [c2] and li["confirmations"][0]["principal"]["role"] == "approver"
    li = _ok(core, "human-confirm-list", {"root": str(root), "subject_digest": D2})
    assert [c["id"] for c in li["confirmations"]] == [c2]
    li = _ok(core, "human-confirm-list", {"root": str(root), "subject_kind": "candidate"})
    assert {c["id"] for c in li["confirmations"]} == {c1, c3}
    li = _ok(core, "human-confirm-list", {"root": str(root), "method": "batch"})
    assert [c["id"] for c in li["confirmations"]] == [c3] and len(li["batches"]) == 1
    li = _ok(core, "human-confirm-list", {"root": str(root), "batch_id": r3["batch_id"]})
    assert [c["id"] for c in li["confirmations"]] == [c3]
    li = _ok(core, "human-confirm-list", {"root": str(root)})
    assert li["filter"]["subject_id"] is None and li["list_digest"] == _dg({k: v for k, v in li.items() if k != "list_digest"})
    # 列表内每条记录可复算/可追人
    for c in li["confirmations"]:
        assert c["principal"]["id"].startswith("human:") and c["principal"]["name"] and c["principal"]["role"]
        assert c["confirmation_digest"] and c["path"] and c["reason"] and c["at"]


# ---------------------------------------------------------------- 10

def test_10_tamper_fail_closed(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    subj = {"kind": "candidate", "id": "cd_tamper", "digest": D1}
    res = _ok(core, "human-confirm", _confirm_req(root, subject=subj))
    cid = res["confirmation_ids"][0]
    path = root / res["confirmation_paths"][0]
    orig = path.read_text(encoding="utf-8")
    rec = json.loads(orig)
    # 改 reason 保留旧 confirmation_digest → 复算不符
    bad = copy.deepcopy(rec); bad["reason"] = "tampered reason"
    path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    vr = _ok(core, "human-confirm-verify", {"root": str(root), "confirmation_id": cid})
    _js("nf-human-confirm-verify", vr)
    assert vr["ok"] is False and any(i["code"] == "NF-HC-040" for i in vr["issues"])
    assert vr["recomputed_digest"] != rec["confirmation_digest"]
    _err(core, "human-confirm-show", {"root": str(root), "confirmation_id": cid}, "NF-HC-040")
    li = _ok(core, "human-confirm-list", {"root": str(root)})
    _js("nf-human-confirmation-list", li)
    assert li["ok"] is False and li["invalid_count"] == 1 and li["count"] == 0
    assert li["invalid"][0]["code"] == "NF-HC-040" and cid in li["invalid"][0]["path"]
    g = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": subj})
    _js("nf-human-gate", g)
    assert g["decision"] == "blocked" and g["subjects"][0]["state"] == "invalid_confirmation"
    assert "confirmation_store_tampered" in g["reasons"] and len(g["invalid_records"]) == 1
    env = _err(core, "human-gate-apply", {"root": str(root), "action": "deliver", "subject": subj, "reason": "x", "confirm": True}, "NF-HC-030")
    _no_write(root, "human-gate-actions")
    # 同内容 confirm 重试不能静默覆盖被改记录
    _err(core, "human-confirm", _confirm_req(root, subject=subj), "NF-HC-051")
    # 改 confirmation_digest 也 fail
    bad2 = copy.deepcopy(rec); bad2["confirmation_digest"] = "0" * 64
    path.write_text(json.dumps(bad2, ensure_ascii=False), encoding="utf-8")
    vr2 = _ok(core, "human-confirm-verify", {"root": str(root), "confirmation_id": cid})
    assert vr2["ok"] is False and vr2["issues"]
    # 改 id 与文件名不一致
    bad3 = copy.deepcopy(rec); bad3["id"] = "hc_" + "9" * 16
    path.write_text(json.dumps(bad3, ensure_ascii=False), encoding="utf-8")
    vr3 = _ok(core, "human-confirm-verify", {"root": str(root), "confirmation_id": cid})
    assert vr3["ok"] is False and any("文件名" in i["message"] or "不符" in i["message"] for i in vr3["issues"])
    # 损坏 JSON
    path.write_text("{not json", encoding="utf-8")
    li = _ok(core, "human-confirm-list", {"root": str(root)})
    assert li["ok"] is False and li["invalid_count"] == 1
    _err(core, "human-confirm-show", {"root": str(root), "confirmation_id": cid}, "NF-HC-040")
    # 恢复原记录后 gate 恢复 allow
    path.write_text(orig, encoding="utf-8")
    g2 = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": subj})
    assert g2["decision"] == "allow" and g2["subjects"][0]["state"] == "confirmed"
    # 批次记录被改 → list invalid NF-HC-041（不静默通过）
    rb = _ok(core, "human-confirm-batch", {"root": str(root), "subjects": [{"kind": "candidate", "id": "cd_bx", "digest": D2}],
                                             "subject_digests": [D2], "principal": dict(ALICE), "reason": "batch x", "confirm": True, "at": AT})
    bp = root / rb["batch_path"]
    b = json.loads(bp.read_text(encoding="utf-8")); b["reason"] = "tampered batch"
    bp.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
    li = _ok(core, "human-confirm-list", {"root": str(root)})
    assert li["ok"] is False and any(i["code"] == "NF-HC-041" for i in li["invalid"])


# ---------------------------------------------------------------- 11

def test_11_cannot_silently_mark_reviewed_apply_is_gated(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    subj = {"kind": "local-run", "id": "lr_0123456789abcdef", "digest": D2}
    # 无确认：mark-reviewed 被 blocked（gate 报告 + apply 零写）
    g = _ok(core, "human-gate", {"root": str(root), "action": "mark-reviewed", "subject": subj})
    assert g["decision"] == "blocked" and g["action"] == "mark-reviewed"
    env = _err(core, "human-gate-apply", {"root": str(root), "action": "mark-reviewed", "subject": subj,
                                           "reason": "mark as reviewed", "confirm": True, "at": AT}, "NF-HC-030")
    _no_write(root, "human-gate-actions", "human-confirmations")
    assert not (root / "human-gate-actions").exists()
    # 确认后 allow 才写 mark-reviewed 回执
    _ok(core, "human-confirm", _confirm_req(root, subject=subj, principal=dict(BOB), reason="reviewed local model output"))
    g = _ok(core, "human-gate", {"root": str(root), "action": "mark-reviewed", "subject": subj})
    assert g["decision"] == "allow" and g["subjects"][0]["confirmation_id"]
    rec = _ok(core, "human-gate-apply", {"root": str(root), "action": "mark-reviewed", "subject": subj,
                                          "reason": "mark as reviewed", "confirm": True, "by": "human:bob", "at": AT})
    _js("nf-human-gate-action", rec)
    assert rec["action"] == "mark-reviewed" and rec["by"] == "human:bob"
    assert rec["confirmations"][0]["confirmation_id"] == g["subjects"][0]["confirmation_id"]
    assert rec["confirmations"][0]["confirmations"][0]["principal"]["name"] == "Bob"
    # 另一内容（不同 digest）仍 blocked：确认不串用
    g2 = _ok(core, "human-gate", {"root": str(root), "action": "mark-reviewed", "subject": {**subj, "digest": D3}})
    assert g2["decision"] == "blocked"


# ---------------------------------------------------------------- 12

def test_12_legacy_v653_task_confirmation_and_old_v646_accepted_true(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    rid, digest = _legacy_task_root(root, status="confirmed", by="王工")
    g = _ok(core, "human-gate", {"root": str(root), "action": "export", "subject": {"kind": "task-result", "id": rid}})
    _js("nf-human-gate", g)
    assert g["decision"] == "allow" and g["subjects"][0]["state"] == "confirmed"
    assert g["subjects"][0]["subject"]["digest"] == digest  # 从已存 result_digest 推导
    assert g["subjects"][0]["confirmations"] == []
    assert g["subjects"][0]["legacy"]["principal"]["id"] == "王工" and g["subjects"][0]["legacy"]["principal"]["kind"] == "human"
    assert g["subjects"][0]["legacy"]["reason"] == "legacy human confirmation"
    # gate-apply 允许并记录 legacy 确认人
    rec = _ok(core, "human-gate-apply", {"root": str(root), "action": "deliver", "subject": {"kind": "task-result", "id": rid}, "reason": "deliver legacy result", "confirm": True, "at": AT})
    _js("nf-human-gate-action", rec)
    assert rec["confirmations"][0]["legacy"]["principal"]["id"] == "王工"
    # 机器 legacy 确认不算（human confirm record 不可由机器）
    root2 = _root(tmp_path, "root2")
    rid2, _ = _legacy_task_root(root2, status="confirmed", by="ai")
    g = _ok(core, "human-gate", {"root": str(root2), "action": "export", "subject": {"kind": "task-result", "id": rid2}})
    assert g["decision"] == "blocked" and g["subjects"][0]["state"] == "invalid_confirmation"
    assert g["subjects"][0]["legacy"] is None
    # pending（未确认）任务结果 → blocked missing
    root3 = _root(tmp_path, "root3")
    rid3, _ = _legacy_task_root(root3, status="pending_confirmation", by="王工")
    g = _ok(core, "human-gate", {"root": str(root3), "action": "export", "subject": {"kind": "task-result", "id": rid3}})
    assert g["decision"] == "blocked" and g["subjects"][0]["state"] == "missing"
    # 篡改 task-confirmation → legacy 不成立（state invalid_confirmation, blocked）
    confp = root2 / "task-confirmations" / f"{rid2}.json"
    c = json.loads(confp.read_text(encoding="utf-8")); c["confirmed_by"] = "李工"
    confp.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    g = _ok(core, "human-gate", {"root": str(root2), "action": "export", "subject": {"kind": "task-result", "id": rid2}})
    assert g["decision"] == "blocked"
    # V6-46 旧 accepted=true 候选不自动算确认（旧语义不改：不修改其 accept 实现；新门仍 blocked）
    root4 = _root(tmp_path, "root4")
    (root4 / "candidates" / "acceptances").mkdir(parents=True)
    (root4 / "candidates" / "acceptances" / "cd_legacy.json").write_text(json.dumps({
        "schema": "nf-candidate-acceptance/1", "acceptance_id": "ca_x", "candidate_id": "cd_legacy",
        "status": "accepted", "accepted": True, "by": "alice"}), encoding="utf-8")
    subj = {"kind": "candidate", "id": "cd_legacy", "digest": D4}
    g = _ok(core, "human-gate", {"root": str(root4), "action": "export", "subject": subj})
    assert g["decision"] == "blocked" and g["subjects"][0]["confirmations"] == []
    # 显式新凭证后 allow
    _ok(core, "human-confirm", _confirm_req(root4, subject=subj))
    g = _ok(core, "human-gate", {"root": str(root4), "action": "export", "subject": subj})
    assert g["decision"] == "allow" and g["subjects"][0]["confirmations"][0]["principal"]["id"] == "human:alice"


# ---------------------------------------------------------------- 13

def test_13_cli_full_flow_human_and_json(core: Path, tmp_path: Path):
    root = _root(tmp_path)
    subj = {"kind": "candidate", "id": "cd_cli", "digest": D1}
    def env_of(cres):
        e = cres.envelope()
        return e
    # 只读 gate 无确认 → blocked（JSON）
    e = env_of(run_cli("--json", "human-confirm", "--root", str(root), "gate", "--action", "export",
                       "--subject-kind", "candidate", "--subject-id", "cd_cli", "--subject-digest", D1))
    assert e["ok"] and e["result"]["decision"] == "blocked"
    # gate-apply blocked → exit 3 NF-HC-030 零写
    p = run_cli("--json", "human-confirm", "--root", str(root), "gate-apply", "--action", "deliver",
                "--subject-kind", "candidate", "--subject-id", "cd_cli", "--subject-digest", D1,
                "--reason", "deliver", "--confirm")
    e = p.envelope(); assert p.returncode == 3 and e["error"]["code"] == "NF-HC-030"
    _no_write(root, "human-gate-actions")
    # 机器身份 → exit 3 NF-HC-002
    p = run_cli("--json", "human-confirm", "--root", str(root), "confirm", "--subject-kind", "candidate",
                "--subject-id", "cd_cli", "--subject-digest", D1, "--principal-id", "model:gpt",
                "--principal-name", "GPT", "--principal-role", "ai", "--reason", "auto", "--confirm")
    e = p.envelope(); assert p.returncode == 3 and e["error"]["code"] == "NF-HC-002"
    # 空 reason → NF-HC-003
    p = run_cli("--json", "human-confirm", "--root", str(root), "confirm", "--subject-kind", "candidate",
                "--subject-id", "cd_cli", "--subject-digest", D1, "--principal-id", "human:alice",
                "--principal-name", "Alice", "--reason", "", "--confirm")
    e = p.envelope(); assert p.returncode == 3 and e["error"]["code"] == "NF-HC-003"
    _no_write(root, "human-confirmations")
    # 合法 confirm（JSON）
    e = env_of(run_cli("--json", "human-confirm", "--root", str(root), "confirm", "--subject-kind", "candidate",
                       "--subject-id", "cd_cli", "--subject-digest", D1, "--principal-id", "human:alice",
                       "--principal-name", "Alice", "--principal-role", "editor", "--reason", "CLI reviewed",
                       "--confirm", "--at", AT))
    cid = e["result"]["confirmation_ids"][0]
    assert e["result"]["already"] is False and e["result"]["principal"]["role"] == "editor"
    # gate allow + 人读含已完成/确认信息
    cr = run_cli("human-confirm", "--root", str(root), "gate", "--action", "export",
                 "--subject-kind", "candidate", "--subject-id", "cd_cli", "--subject-digest", D1)
    text = cr.stdout
    assert cr.returncode == 0 and "decision=allow" in text and "confirmed" in text and "human:alice" in text and "CLI reviewed" in text
    e = run_cli("--json", "human-confirm", "--root", str(root), "gate", "--action", "export",
                "--subject-kind", "candidate", "--subject-id", "cd_cli", "--subject-digest", D1).envelope()
    assert e["result"]["decision"] == "allow" and e["result"]["subjects"][0]["confirmations"][0]["confirmation_id"] == cid
    # gate-apply 放行
    e = env_of(run_cli("--json", "human-confirm", "--root", str(root), "gate-apply", "--action", "deliver",
                       "--subject-kind", "candidate", "--subject-id", "cd_cli", "--subject-digest", D1,
                       "--reason", "CLI deliver", "--confirm", "--by", "human:alice", "--at", AT))
    assert e["result"]["schema"] == "nf-human-gate-action/1" and e["result"]["already"] is False
    # show / verify / list 人读 + JSON
    sh = run_cli("human-confirm", "--root", str(root), "show", "--confirmation-id", cid)
    assert sh.returncode == 0 and "Alice" in sh.stdout and "human:alice" in sh.stdout and "CLI reviewed" in sh.stdout and "editor" in sh.stdout
    vr = run_cli("--json", "human-confirm", "--root", str(root), "verify", "--confirmation-id", cid).envelope()
    assert vr["result"]["ok"] is True
    li = run_cli("--json", "human-confirm", "--root", str(root), "list", "--principal-id", "human:alice").envelope()
    assert li["result"]["count"] == 1 and li["result"]["ok"] is True
    # 非 AI 免确认
    e = env_of(run_cli("--json", "human-confirm", "--root", str(root), "gate", "--action", "export",
                       "--subject-kind", "artifact", "--subject-id", "manual", "--subject-digest", D4, "--non-ai"))
    assert e["result"]["decision"] == "allow" and e["result"]["subjects"][0]["state"] == "non_ai"
    # CLI batch：显式列出 2 项 + 缺项错误
    subs = [{"kind": "candidate", "id": "cd_cli_b1", "digest": D2}, {"kind": "candidate", "id": "cd_cli_b2", "digest": D3}]
    sf = tmp_path / "subjects.json"; sf.write_text(json.dumps(subs, ensure_ascii=False), encoding="utf-8")
    p = run_cli("--json", "human-confirm", "--root", str(root), "batch", "--subjects-file", str(sf),
                "--subject-digest", D2, "--principal-id", "human:bob", "--principal-name", "Bob",
                "--principal-role", "approver", "--reason", "batch CLI", "--confirm", "--at", AT)
    e = p.envelope(); assert p.returncode == 3 and e["error"]["code"] == "NF-HC-020" and D3 in e["error"]["message"]
    p = run_cli("--json", "human-confirm", "--root", str(root), "batch", "--subjects-file", str(sf),
                "--subject-digest", D2, "--subject-digest", D3, "--principal-id", "human:bob", "--principal-name", "Bob",
                "--principal-role", "approver", "--reason", "batch CLI", "--confirm", "--at", AT)
    e = p.envelope(); assert p.returncode == 0 and e["result"]["action"] == "batch" and e["result"]["count"] == 2
    assert e["result"]["method"] == "batch" and e["result"]["batch_id"].startswith("hcb_")
    # CLI 不合法 confirmation id / show 未找到
    p = run_cli("--json", "human-confirm", "--root", str(root), "show", "--confirmation-id", "hc_" + "e" * 16)
    e = p.envelope(); assert p.returncode == 3 and e["error"]["code"] == "NF-HC-005"


# ---------------------------------------------------------------- 14

def test_14_perf_permissions_registry_consent_and_legacy_regression(core: Path, tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _root(tmp_path)
    # 性能：40 项 batch + 40 项 gate（含 3 次重复），留余量
    N = 40
    dgs = [hashlib.sha256(f"v656-subject-{i}".encode()).hexdigest() for i in range(N)]
    subs = [{"kind": "candidate", "id": f"cd_perf_{i}", "digest": dgs[i]} for i in range(N)]
    t0 = time.perf_counter()
    res = _ok(core, "human-confirm-batch", {"root": str(root), "subjects": subs, "subject_digests": dgs,
                                             "principal": dict(ALICE), "reason": "bulk explicit review", "confirm": True, "at": AT})
    t_batch = time.perf_counter() - t0
    assert res["count"] == N and len(res["confirmation_ids"]) == N
    t0 = time.perf_counter()
    for _ in range(3):
        g = _ok(core, "human-gate", {"root": str(root), "action": "deliver", "subjects": subs})
    t_gate = time.perf_counter() - t0
    assert g["decision"] == "allow" and g["summary"]["confirmed"] == N
    perf_results.append(perf_gate.check_samples("v6_56_e2e.t_batch.max", budget_ms=10000.0, metric="max", samples_ms=[(t_batch) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_56_e2e.t_gate.max", budget_ms=10000.0, metric="max", samples_ms=[(t_gate) * 1000.0], environment=_perf_env))
    # 权限矩阵：读免 consent、写需 consent+edit+confirm+reason
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    assert len(reg["entries"]) == 862
    for op in READ_OPS:
        e = by[op]
        assert e["consent_required"] is False and e["capability"] is None and e["side_effect"] == "none" and e["annotations"]["readOnlyHint"] is True
    for op in WRITE_OPS:
        e = by[op]
        assert e["consent_required"] is True and e["capability"] == "edit" and e["side_effect"] == "fs_write" and e["annotations"]["readOnlyHint"] is False
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert all(caps.get(op) == "edit" for op in WRITE_OPS)
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    text = json.dumps(mcp, ensure_ascii=False)
    for op in OPS:
        assert op in text, op
    # 写 op 缺 confirm 永远零写（显式护栏）；读 op 零写 root
    before = sorted(str(p.relative_to(root)) for p in root.rglob("*"))
    for op, req in (("human-gate", {"root": str(root), "action": "export", "subject": {"kind": "candidate", "id": "cd_perf_0", "digest": dgs[0]}}),
                    ("human-confirm-list", {"root": str(root)}),
                    ("human-confirm-verify", {"root": str(root), "confirmation_id": res["confirmation_ids"][0]})):
        _ok(core, op, req)
    after = sorted(str(p.relative_to(root)) for p in root.rglob("*"))
    assert before == after, "只读 op 不得写 root"
    env = _err(core, "human-confirm", {"root": str(root), "subject": subs[0], "principal": dict(BOB), "reason": "no confirm"}, "NF-HC-003")
    _err(core, "human-gate-apply", {"root": str(root), "action": "export", "subject": {"kind": "candidate", "id": "cd_no", "digest": D4}, "reason": "x"}, "NF-HC-003")
    assert sorted(str(p.relative_to(root)) for p in root.rglob("*")) == after
    # 旧 V6-46 / V6-53 语义未被本模块修改：对应既有测试文件包含原断言（不在本测试里重跑整套）
    v646 = (REPO / "app" / "tests" / "test_v6_46_e2e.py").read_text(encoding="utf-8")
    v653 = (REPO / "app" / "tests" / "test_v6_53_e2e.py").read_text(encoding="utf-8")
    assert "candidate-accept" in v646 and "task-package-confirm" in v653
    assert "nf-human-confirmation" not in (REPO / "app" / "core" / "src" / "candidate.rs").read_text(encoding="utf-8")
    assert "nf-human-confirmation" not in (REPO / "app" / "core" / "src" / "offline_task_package.rs").read_text(encoding="utf-8")
    perf_gate.enforce(perf_results)
