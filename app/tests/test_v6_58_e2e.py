"""V6-58 统一任务中心 e2e（14 道）。

覆盖：
1 schema/fixtures/registry/docs/errors/Studio 静态 + 生成器 --check；
2 五 kind submit + CLI/MCP/Studio 同一列表 + filter/排序/digest；
3 五 kind run：每步 progress/steps/logs 落盘、产物 path+sha256 可定位、verify 过；
4 每步持久化 + running 中取消立即生效（不再推进/不写产物）+ queued 取消；
5 取消已完成/失败不变（exit 1 refused）+ 已取消幂等 + 并发 cancel；
6 失败 error{code,message,fix,step}/日志 error；retry 新 attempt 保留父失败历史；补输入后成功；
7 retry 幂等（retry_key）与多次 retry；submit idempotency 同键同请求/异请求冲突；
8 产物被改 verify 报 NF-TC-032；成功后 re-run 幂等不重复产物；恢复/跳过已 done 步骤；
9 重启恢复：新进程 show/list/logs/artifacts 同 state/progress/logs/digest；崩溃遗留 run lock → --resume 接管不丢不重复；
10 tamper fail-closed：改任务记录→show/run/cancel/retry NF-TC-003，list invalid，verify ok=false+NF-TC-030；事件链坏→NF-TC-031；
11 CLI 契约/consent/权限：缺 --confirm→NF-TC-004、空 --reason→NF-TC-005 零写；只读免 confirm；写 op 都需 confirm+reason；
12 MCP/registry/consent parity：mcp-capability-tools 8 op、readOnly/consent/side_effect、protocol capabilities edit；
13 性能/大输入/大日志/limit+level+truncated；
14 回归：surface-matrix verify/--check 生成器 + 既有 schema 计数 365 + 计划 §10。
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import core  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FIX = REPO / "app" / "fixtures" / "task-center"
PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V6-58_UNIFIED_TASK_CENTER_TOP_BENCHMARK.md"
VALID_DIR = REPO / "app" / "fixtures" / "schema" / "valid"
INVALID_DIR = REPO / "app" / "fixtures" / "schema" / "invalid"
TASK_SCHEMAS = ["nf-task-center", "nf-task-center-operation", "nf-task-center-list", "nf-task-center-log", "nf-task-center-verify"]


def _dg(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _call(op: str, req: dict) -> dict:
    env = core.call(op, req)
    if not env["ok"]:
        err = env.get("error") or {}
        raise AppError(err.get("code", "NF-E-005"), message=err.get("message"), fix=err.get("fix"),
                       path=err.get("path"), exit=int(env.get("exit", 3)))
    return env["result"]


def _submit(root: Path, **kw) -> dict:
    req = {"root": str(root), "kind": "import", "title": "t", "confirm": True, "reason": "e2e submit"}
    if "input" not in kw and "content" not in kw:
        req["content"] = json.dumps([{"id": 1}, {"id": 2}])
    req.update(kw)
    return _call("task-center-submit", req)


def _run(root: Path, tid: str, **kw) -> dict:
    req = {"root": str(root), "id": tid, "confirm": True, "reason": "e2e run"}
    req.update(kw)
    return _call("task-center-run", req)


def _cli_env() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    return env


def _spawn(args: list[str]) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-X", "utf8", "-m", "nf_app", *args], cwd=str(REPO), env=_cli_env(),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _wait_progress(root: Path, tid: str, minimum: int = 1, timeout: float = 20.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = _call("task-center-show", {"root": str(root), "id": tid})
        if last["progress"]["current"] >= minimum or last["status"] in ("succeeded", "failed", "cancelled"):
            return last
        time.sleep(0.05)
    raise AssertionError(f"progress did not reach {minimum}: {last and last['progress']}")


# ---------------------------------------------------------------- 1
def test_01_schema_fixtures_registry_docs_errors_and_studio_static():
    for stem in TASK_SCHEMAS:
        schema = json.loads((SCHEMA_DIR / f"{stem}.schema.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
        doc = json.loads((VALID_DIR / stem / "valid.json").read_text(encoding="utf-8"))
        errors = list(jsonschema.Draft202012Validator(schema).iter_errors(doc))
        assert errors == [], (stem, [e.message for e in errors])
        invalids = sorted((INVALID_DIR / stem).glob("*.json"))
        assert len(invalids) >= 2, (stem, invalids)
        for p in invalids:
            bad = json.loads(p.read_text(encoding="utf-8"))
            assert list(jsonschema.Draft202012Validator(schema).iter_errors(bad)), f"{p.name} 未被拒"
    assert len(list(SCHEMA_DIR.glob("*.schema.json"))) == 383
    codes = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for code in ("NF-TC-001", "NF-TC-002", "NF-TC-003", "NF-TC-004", "NF-TC-005", "NF-TC-006", "NF-TC-007", "NF-TC-010",
                 "NF-TC-011", "NF-TC-030", "NF-TC-031", "NF-TC-032", "NF-TC-101", "NF-TC-102", "NF-TC-103", "NF-TC-104"):
        assert code in codes, code
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    for op in ("task-center-submit", "task-center-run", "task-center-cancel", "task-center-retry",
               "task-center-show", "task-center-list", "task-center-logs", "task-center-verify"):
        assert op in by, op
        assert by[op]["surfaces"]["cli"] and by[op]["surfaces"]["mcp"], op
    for op in ("task-center-show", "task-center-list", "task-center-logs", "task-center-verify"):
        assert by[op]["annotations"]["readOnlyHint"] is True and by[op]["side_effect"] == "none", op
        assert by[op]["consent_required"] is False and by[op]["capability"] is None, op
    for op in ("task-center-submit", "task-center-run", "task-center-cancel", "task-center-retry"):
        assert by[op]["annotations"]["readOnlyHint"] is False and by[op]["side_effect"] == "fs_write", op
        assert by[op]["consent_required"] is True and by[op]["capability"] == "edit", op
        assert any(x["name"].endswith("-real") for x in by[op]["examples"]), (op, "缺实跑 golden 例")
    cli_doc = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    assert "## 54. " in cli_doc and "nf task-center" in cli_doc and "nf-task-center/1" in cli_doc
    for tok in ("task-center-submit", "task-center-verify", "NF-TC-101", "nf-task-center-operation/1"):
        assert tok in cli_doc, tok
    # Studio 静态接线（读前端源码/C# 字面调用；未构建 WinUI）
    win = REPO / "app" / "windows" / "src"
    svc = (win / "NFStudio.App.Core" / "TaskCenterService.cs").read_text(encoding="utf-8")
    for op in ("task-center-submit", "task-center-run", "task-center-show", "task-center-list",
               "task-center-logs", "task-center-cancel", "task-center-retry", "task-center-verify"):
        assert f'Call("{op}"' in svc, op
    page = (win / "NFStudio.App" / "Pages" / "TaskCenterPage.xaml").read_text(encoding="utf-8")
    code = (win / "NFStudio.App" / "Pages" / "TaskCenterPage.xaml.cs").read_text(encoding="utf-8")
    for token in ("统一任务中心", "AutomationProperties.LiveSetting", "AccessKey=", "TasksList", "ArtifactsList", "LogsList", "OnCancel", "OnRetry", "OnVerify"):
        assert token in page or token in code, token
    assert "TaskCenterService? TaskCenter" in (win / "NFStudio.App" / "AppServices.cs").read_text(encoding="utf-8")
    assert "OnTaskCenter" in (win / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert 'x:Name="TaskCenterNav"' in (win / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py", "scripts/agent_tools.py", "scripts/nf_surface_matrix.py"):
        p = subprocess.run([sys.executable, "-X", "utf8", str(REPO / script), "--check"], cwd=str(REPO),
                           capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, script + " --check 红：" + p.stdout + p.stderr
    p = subprocess.run([sys.executable, "-X", "utf8", str(REPO / "app" / "scripts" / "app_ops.py"), "--check"], cwd=str(REPO),
                       capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0, p.stdout + p.stderr


# ---------------------------------------------------------------- 2
def test_02_submit_all_kinds_same_list_cli_mcp_studio_and_filters(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "inputs").mkdir()
    for nm in ("import.json", "assemble.json", "brief.md", "ccos-task.json"):
        (root / "inputs" / nm).write_text((FIX / "root" / "inputs" / nm).read_text(encoding="utf-8"), encoding="utf-8")
    r = run_cli("task-center", "--root", str(root), "submit", "--kind", "import", "--title", "cli import",
                "--input", str(root / "inputs" / "import.json"), "--confirm", "--reason", "cli submit", "--json")
    env = r.envelope()
    t_cli = env["result"]["task"]
    assert t_cli["submitted_via"] == "cli" and t_cli["status"] == "queued" and t_cli["progress"]["current"] == 0
    assert t_cli["steps"][0]["status"] == "pending" and len(t_cli["steps"]) == 4
    t_mcp = _submit(root, kind="assemble", title="mcp assemble", input="inputs/assemble.json", submitted_via="mcp")["task"]
    t_studio = _submit(root, kind="export", title="studio export", input="inputs/brief.md", submitted_via="studio")["task"]
    t_ccos = _submit(root, kind="ccos", title="ccos", input="inputs/ccos-task.json", submitted_via="mcp")["task"]
    t_ai = _submit(root, kind="ai", title="ai", content="hello unified task center\nsecond line", submitted_via="cli")["task"]
    assert {t["submitted_via"] for t in (t_cli, t_mcp, t_studio)} == {"cli", "mcp", "studio"}
    lst = _call("task-center-list", {"root": str(root)})
    assert lst["schema"] == "nf-task-center-list/1" and lst["count"] == 5 and lst["total"] == 5 and lst["invalid"] == []
    ids = [x["id"] for x in lst["tasks"]]
    for t in (t_cli, t_mcp, t_studio, t_ccos, t_ai):
        assert t["id"] in ids
    assert {x["kind"] for x in lst["tasks"]} == {"import", "assemble", "export", "ccos", "ai"}
    assert {x["submitted_via"] for x in lst["tasks"]} == {"cli", "mcp", "studio"}
    order = [(x["created_at"], x["id"]) for x in lst["tasks"]]
    assert order == sorted(order), "list 应按 created_at,id 升序"
    assert lst["list_digest"] == _dg({k: v for k, v in lst.items() if k != "list_digest"})
    for item in lst["tasks"]:
        shown = _call("task-center-show", {"root": str(root), "id": item["id"]})
        assert shown["task_digest"] == item["task_digest"], item["id"]
    f1 = _call("task-center-list", {"root": str(root), "kind": "ai"})
    assert [x["id"] for x in f1["tasks"]] == [t_ai["id"]] and f1["count"] == 1 and f1["total"] == 5
    f2 = _call("task-center-list", {"root": str(root), "submitted_via": "mcp"})
    assert {x["id"] for x in f2["tasks"]} == {t_mcp["id"], t_ccos["id"]}
    f3 = _call("task-center-list", {"root": str(root), "status": "succeeded"})
    assert f3["count"] == 0 and f3["total"] == 5
    f4 = _call("task-center-list", {"root": str(root), "kind": "import", "submitted_via": "cli", "status": "queued"})
    assert [x["id"] for x in f4["tasks"]] == [t_cli["id"]]
    cli_list = run_cli("task-center", "--root", str(root), "list", "--kind", "ai", "--json").envelope()["result"]
    assert cli_list["list_digest"] == f1["list_digest"]


# ---------------------------------------------------------------- 3
def test_03_run_five_kinds_progress_artifacts_verify(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "inputs").mkdir()
    for nm in ("import.json", "assemble.json", "brief.md", "ccos-task.json"):
        (root / "inputs" / nm).write_text((FIX / "root" / "inputs" / nm).read_text(encoding="utf-8"), encoding="utf-8")
    cases = [
        ("import", {"input": "inputs/import.json"}, "imported.json", "payload"),
        ("assemble", {"input": "inputs/assemble.json"}, "assembled.md", "document"),
        ("export", {"input": "inputs/brief.md"}, "export.json", "report"),
        ("ccos", {"input": "inputs/ccos-task.json"}, "ccos-payload.json", "payload"),
        ("ai", {"input": "inputs/brief.md"}, "ai-draft.json", "report"),
    ]
    for kind, extra, filename, akind in cases:
        t = _submit(root, kind=kind, title=f"{kind} case", **extra)["task"]
        assert t["status"] == "queued"
        res = _run(root, t["id"])
        task = res["task"]
        assert res["ok"] is True and task["status"] == "succeeded", (kind, task["error"])
        assert task["progress"] == {"current": 4, "total": 4, "percent": 100, "message": "全部步骤完成"}
        assert [s["status"] for s in task["steps"]] == ["done", "done", "done", "done"]
        assert all(s.get("started_at") and s.get("finished_at") for s in task["steps"])
        seqs = [l["seq"] for l in task["logs"]]
        assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs) and seqs[0] == 0
        assert any("step 1/4 started" in l["message"] for l in task["logs"])
        assert any("sha256" in l["message"] for l in task["logs"])
        assert len(task["artifacts"]) == 1, task["artifacts"]
        a = task["artifacts"][0]
        assert a["kind"] == akind and a["path"] == f"task-center/artifacts/{t['id']}/{filename}" and a["bytes"] > 0
        assert a["digest"] == _sha_file(root / a["path"])
        assert a["label"]
        ver = _call("task-center-verify", {"root": str(root), "id": t["id"]})
        assert ver["ok"] is True and ver["events_ok"] is True and ver["events_checked"] >= 6 and ver["issues"] == []
        assert ver["verify_digest"] == _dg({k: v for k, v in ver.items() if k != "verify_digest"})
        if kind == "import":
            body = json.loads((root / a["path"]).read_text(encoding="utf-8"))
            assert body["schema"] == "nf-tc-imported/1" and body["count"] == 3 and len(body["items"]) == 3 and body["source_digest"]
        elif kind == "assemble":
            body = (root / a["path"]).read_text(encoding="utf-8")
            assert "# 季度复盘" in body and "## 成果" in body and "## 风险" in body
        elif kind == "export":
            body = json.loads((root / a["path"]).read_text(encoding="utf-8"))
            assert body["schema"] == "nf-tc-export/1" and "统一任务中心" in body["text"]
        elif kind == "ccos":
            body = json.loads((root / a["path"]).read_text(encoding="utf-8"))
            assert body["schema"] == "nf-tc-ccos-local-payload/1" and body["task_id"] == "ccos-demo-001" and body["task_digest"]
        else:
            body = json.loads((root / a["path"]).read_text(encoding="utf-8"))
            assert body["schema"] == "nf-tc-ai-local-draft/1" and body["method"] == "deterministic-extractive/1"
            assert "统一任务中心" in body["summary"] and body["char_count"] > 0
        lg = _call("task-center-logs", {"root": str(root), "id": t["id"], "limit": 1000})
        assert lg["total"] == len(task["logs"]) and lg["count"] == len(task["logs"]) and lg["truncated"] is False
        assert lg["task_digest"] == task["task_digest"]
        assert lg["log_digest"] == _dg({k: v for k, v in lg.items() if k != "log_digest"})
    assert _call("task-center-list", {"root": str(root), "status": "succeeded"})["count"] == 5


# ---------------------------------------------------------------- 4
def test_04_progress_each_step_and_cancel_running_immediate(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    root.mkdir()
    tq = _submit(root, kind="import", title="queued cancel")["task"]
    cq = _call("task-center-cancel", {"root": str(root), "id": tq["id"], "confirm": True, "reason": "cancel before run"})
    assert cq["ok"] is True and cq["changed"] is True and cq["cancelled"] is True
    shown = _call("task-center-show", {"root": str(root), "id": tq["id"]})
    assert shown["status"] == "cancelled" and shown["cancel_requested"] is True
    assert shown["progress"]["current"] == 0 and shown["progress"]["percent"] == 0
    assert all(s["status"] == "pending" for s in shown["steps"])
    run_after = run_cli("task-center", "--root", str(root), "run", "--id", tq["id"], "--confirm", "--reason", "x", "--json")
    env = run_after.envelope()
    assert env["exit"] == 1 and env["error"]["code"] == "NF-TC-011"
    assert env["result"]["task"]["status"] == "cancelled" and env["result"]["refused"] is True
    tr = _submit(root, kind="import", title="running cancel", content=json.dumps([{"id": i} for i in range(5)]), pace_ms=1200)["task"]
    proc = _spawn(["task-center", "--root", str(root), "run", "--id", tr["id"], "--confirm", "--reason", "run for cancel", "--json"])
    try:
        mid = _wait_progress(root, tr["id"], minimum=1, timeout=20)
        assert mid["status"] in ("running", "succeeded"), mid["status"]
        if mid["status"] == "running":
            assert mid["progress"]["current"] == 1 and mid["progress"]["percent"] == 25
            assert mid["steps"][0]["status"] == "done" and mid["steps"][1]["status"] in ("running", "pending")
            assert mid["artifacts"] == [], "写产物在 step 3；取消应在其之前生效"
            t0 = time.time()
            c = run_cli("task-center", "--root", str(root), "cancel", "--id", tr["id"], "--confirm", "--reason", "stop now", "--json")
            cenv = c.envelope()
            dt = time.time() - t0
            perf_results.append(perf_gate.check_samples("v6_58_e2e.cancel_response.max", budget_ms=5000.0, metric="max", samples_ms=[(dt) * 1000.0], environment=_perf_env))
            assert cenv["result"]["cancelled"] is True and cenv["result"]["changed"] is True
            assert cenv["result"]["task"]["status"] == "cancelled"
    finally:
        try:
            out, err = proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
    assert proc.returncode == 0, (proc.returncode, out[-500:], err[-800:])
    final = _call("task-center-show", {"root": str(root), "id": tr["id"]})
    assert final["status"] == "cancelled" and final["cancel_requested"] is True
    assert final["artifacts"] == [], "取消后不得再有产物写入"
    assert not (root / "task-center" / "artifacts" / tr["id"]).exists(), "取消后 artifacts 目录不应存在"
    assert final["progress"]["current"] <= 2, final["progress"]
    assert final["progress"]["message"].startswith("已取消"), final["progress"]["message"]
    assert final["steps"][0]["status"] == "done"
    assert all(s["status"] in ("done", "cancelled", "pending") for s in final["steps"])
    assert any(l["level"] == "warn" and "cancel requested" in l["message"] for l in final["logs"])
    again = _call("task-center-run", {"root": str(root), "id": tr["id"], "confirm": True, "reason": "after cancel"})
    assert again["ok"] is False and again["refused"] is True and again["task"]["status"] == "cancelled"
    assert again["task"]["task_digest"] == final["task_digest"]
    perf_gate.enforce(perf_results)


# ---------------------------------------------------------------- 5
def test_05_cancel_terminal_unchanged_idempotent_and_concurrent(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    t = _submit(root, kind="export", content="done text")["task"]
    done = _run(root, t["id"])["task"]
    assert done["status"] == "succeeded"
    r = run_cli("task-center", "--root", str(root), "cancel", "--id", t["id"], "--confirm", "--reason", "too late", "--json")
    env = r.envelope()
    assert env["exit"] == 1 and env["error"]["code"] == "NF-TC-011"
    res = env["result"]
    assert res["ok"] is False and res["refused"] is True and res["cancelled"] is False and res["changed"] is False
    assert res["task"]["task_digest"] == done["task_digest"]
    after = _call("task-center-show", {"root": str(root), "id": t["id"]})
    assert after == done, "取消已完成任务不得改任何字段/结果"
    assert _sha_file(root / done["artifacts"][0]["path"]) == done["artifacts"][0]["digest"]
    tf = _submit(root, kind="export", input=str(root / "nope.txt"))["task"]
    run_cli("task-center", "--root", str(root), "run", "--id", tf["id"], "--confirm", "--reason", "fail it", "--json")
    failed = _call("task-center-show", {"root": str(root), "id": tf["id"]})
    assert failed["status"] == "failed"
    cf = _call("task-center-cancel", {"root": str(root), "id": tf["id"], "confirm": True, "reason": "cancel failed"})
    assert cf["ok"] is False and cf["refused"] is True and cf["task"]["status"] == "failed"
    assert _call("task-center-show", {"root": str(root), "id": tf["id"]})["task_digest"] == failed["task_digest"]
    tq = _submit(root, kind="ai", content="queued for concurrent cancel")["task"]
    c1 = _call("task-center-cancel", {"root": str(root), "id": tq["id"], "confirm": True, "reason": "first"})
    c2 = _call("task-center-cancel", {"root": str(root), "id": tq["id"], "confirm": True, "reason": "second"})
    assert c1["changed"] is True and c2["already"] is True and c2["changed"] is False and c2["cancelled"] is True
    assert c2["task"]["task_digest"] == c1["task"]["task_digest"]
    tc = _submit(root, kind="ai", content="concurrent cancel race")["task"]
    p1 = _spawn(["task-center", "--root", str(root), "cancel", "--id", tc["id"], "--confirm", "--reason", "race 1", "--json"])
    p2 = _spawn(["task-center", "--root", str(root), "cancel", "--id", tc["id"], "--confirm", "--reason", "race 2", "--json"])
    o1, e1 = p1.communicate(timeout=30)
    o2, e2 = p2.communicate(timeout=30)
    assert p1.returncode == 0 and p2.returncode == 0, (p1.returncode, p2.returncode, e1[-300:], e2[-300:])
    changed = {json.loads(o)["result"]["changed"] for o in (o1.decode("utf-8"), o2.decode("utf-8"))}
    assert changed == {True, False}, changed
    v = _call("task-center-verify", {"root": str(root), "id": tc["id"]})
    assert v["ok"] is True, v["issues"]


# ---------------------------------------------------------------- 6
def test_06_failure_error_fix_log_retry_new_attempt_and_success(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    missing = root / "inputs" / "later.md"
    r = run_cli("task-center", "--root", str(root), "submit", "--kind", "export", "--title", "retryable", "--input", str(missing),
                "--confirm", "--reason", "submit failing input", "--json")
    tid = r.envelope()["result"]["task"]["id"]
    rr = run_cli("task-center", "--root", str(root), "run", "--id", tid, "--confirm", "--reason", "run it", "--json")
    env = rr.envelope()
    assert env["exit"] == 1 and env["error"]["code"] == "NF-TC-101"
    failed = env["result"]["task"]
    assert failed["status"] == "failed" and failed["progress"]["current"] == 0
    err = failed["error"]
    assert err["code"] == "NF-TC-101" and err["step"] == 0 and err["message"] and err["fix"], err
    assert "later.md" in err["message"]
    assert failed["steps"][0]["status"] == "failed" and failed["steps"][0]["message"].startswith("[NF-TC-101]")
    assert failed["steps"][2]["status"] == "pending" and failed["artifacts"] == []
    last = failed["logs"][-1]
    assert last["level"] == "error" and "NF-TC-101" in last["message"] and "fix" in last["message"]
    parent_digest = failed["task_digest"]
    rt = run_cli("task-center", "--root", str(root), "retry", "--id", tid, "--retry-key", "rk-1", "--confirm", "--reason", "fix input", "--json")
    renv = rt.envelope()
    assert renv["exit"] == 0
    new = renv["result"]["task"]
    assert new["id"] != tid and new["attempt"] == 2 and new["retry_of"] == tid and new["status"] == "queued"
    assert new["retry_key"] == "rk-1" and new["error"] is None and new["artifacts"] == []
    assert new["request_digest"] == failed["request_digest"], "重试复用同一请求摘要"
    assert any("retry attempt 2" in l["message"] for l in new["logs"])
    parent = _call("task-center-show", {"root": str(root), "id": tid})
    assert parent["status"] == "failed" and parent["task_digest"] == parent_digest
    assert parent["logs"] == failed["logs"] and parent["error"] == failed["error"]
    missing.parent.mkdir(exist_ok=True)
    missing.write_text("late delivered text\n", encoding="utf-8")
    ok = _run(root, new["id"])["task"]
    assert ok["status"] == "succeeded" and ok["progress"]["current"] == 4
    a = ok["artifacts"][0]
    assert a["path"] == f"task-center/artifacts/{new['id']}/export.json"
    assert _sha_file(root / a["path"]) == a["digest"]
    assert json.loads((root / a["path"]).read_text(encoding="utf-8"))["text"].strip() == "late delivered text"
    assert _call("task-center-verify", {"root": str(root), "id": new["id"]})["ok"] is True
    r2 = run_cli("task-center", "--root", str(root), "retry", "--id", new["id"], "--confirm", "--reason", "again", "--json")
    e2 = r2.envelope()
    assert e2["exit"] == 1 and e2["error"]["code"] == "NF-TC-011" and e2["result"]["refused"] is True
    assert e2["result"]["task"]["task_digest"] == ok["task_digest"]
    assert _call("task-center-show", {"root": str(root), "id": new["id"]})["task_digest"] == ok["task_digest"]


# ---------------------------------------------------------------- 7
def test_07_retry_idempotent_multiple_attempts_and_submit_idempotency(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    k = "submit-key-1"
    s1 = _submit(root, kind="ai", title="idem", content="same content", idempotency_key=k)
    s2 = _submit(root, kind="ai", title="idem", content="same content", idempotency_key=k)
    assert s1["changed"] is True and s2["already"] is True and s2["changed"] is False
    assert s2["task"]["id"] == s1["task"]["id"] and s2["task"]["task_digest"] == s1["task"]["task_digest"]
    assert _call("task-center-list", {"root": str(root)})["count"] == 1
    with pytest.raises(AppError) as ei:
        _submit(root, kind="ai", title="idem", content="different content", idempotency_key=k)
    assert ei.value.code == "NF-TC-010"
    assert _call("task-center-list", {"root": str(root)})["count"] == 1
    tf = _submit(root, kind="export", title="will fail", input=str(root / "missing.txt"))["task"]
    _run(root, tf["id"])
    r1 = _call("task-center-retry", {"root": str(root), "id": tf["id"], "retry_key": "rk-A", "confirm": True, "reason": "retry A"})
    r2 = _call("task-center-retry", {"root": str(root), "id": tf["id"], "retry_key": "rk-A", "confirm": True, "reason": "retry A again"})
    assert r1["changed"] is True and r2["already"] is True and r2["changed"] is False
    assert r2["task"]["id"] == r1["task"]["id"] and r1["task"]["attempt"] == 2 and r1["task"]["retry_of"] == tf["id"]
    r3 = _call("task-center-retry", {"root": str(root), "id": tf["id"], "retry_key": "rk-B", "confirm": True, "reason": "retry B"})
    assert r3["changed"] is True and r3["task"]["id"] not in (r1["task"]["id"], tf["id"])
    assert r3["task"]["attempt"] == 2 and r3["task"]["retry_of"] == tf["id"]
    rej = _call("task-center-retry", {"root": str(root), "id": r1["task"]["id"], "confirm": True, "reason": "no"})
    assert rej["ok"] is False and rej["refused"] is True and rej["reason"].startswith("parent_not_failed")
    _run(root, r1["task"]["id"])
    r4 = _call("task-center-retry", {"root": str(root), "id": r1["task"]["id"], "retry_key": "rk-C", "confirm": True, "reason": "third"})
    assert r4["task"]["attempt"] == 3 and r4["task"]["retry_of"] == r1["task"]["id"]
    lst = _call("task-center-list", {"root": str(root)})
    assert lst["count"] == 5 and lst["invalid"] == []
    retries = [x for x in lst["tasks"] if x["retry_of"]]
    assert len(retries) == 3
    assert all(x["attempt"] in (2, 3) for x in retries)


# ---------------------------------------------------------------- 8
def test_08_artifact_tamper_verify_rerun_idempotent_and_valid_artifact(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.json").write_text((FIX / "root" / "inputs" / "assemble.json").read_text(encoding="utf-8"), encoding="utf-8")
    t = _submit(root, kind="assemble", title="assemble doc", input="a.json")["task"]
    done = _run(root, t["id"])["task"]
    assert done["status"] == "succeeded"
    a = done["artifacts"][0]
    ap = root / a["path"]
    orig = ap.read_bytes()
    assert _sha_file(ap) == a["digest"]
    ap.write_bytes(orig + b"\nTAMPERED\n")
    bad_sha = _sha_file(ap)
    ver = _call("task-center-verify", {"root": str(root), "id": t["id"]})
    assert ver["ok"] is False and ver["events_ok"] is True and ver["issues"]
    assert any(i["code"] == "NF-TC-032" for i in ver["issues"])
    assert ver["artifacts"][0]["ok"] is False and ver["artifacts"][0]["exists"] is True and ver["artifacts"][0]["actual_digest"] == bad_sha
    assert ver["artifacts"][0]["digest"] == a["digest"]
    again = _run(root, t["id"])
    assert again["ok"] is True and again["already"] is True and again["changed"] is False
    assert again["task"]["task_digest"] == done["task_digest"]
    assert again["task"]["artifacts"] == done["artifacts"]
    assert len(list((root / "task-center" / "artifacts" / t["id"]).iterdir())) == 1
    assert _sha_file(ap) == bad_sha, "已终态任务 re-run 不得改写产物（篡改保持被 verify 指出）"
    ap.unlink()
    ver2 = _call("task-center-verify", {"root": str(root), "id": t["id"]})
    assert ver2["ok"] is False and ver2["artifacts"][0]["exists"] is False and any(i["code"] == "NF-TC-032" for i in ver2["issues"])
    ap.write_bytes(orig)
    ver3 = _call("task-center-verify", {"root": str(root), "id": t["id"]})
    assert ver3["ok"] is True and ver3["issues"] == []
    assert _call("task-center-show", {"root": str(root), "id": t["id"]})["artifacts"] == done["artifacts"]


# ---------------------------------------------------------------- 9
def test_09_restart_recovery_and_crash_resume_no_loss_no_duplicate(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    t = _submit(root, kind="import", title="restart", content=json.dumps([{"i": i} for i in range(8)]))["task"]
    first = _run(root, t["id"])["task"]
    show = run_cli("task-center", "--root", str(root), "show", "--id", t["id"], "--json").envelope()["result"]
    assert show == first, "新进程 show 必须读回同一记录"
    lst = run_cli("task-center", "--root", str(root), "list", "--json").envelope()["result"]
    row = next(x for x in lst["tasks"] if x["id"] == t["id"])
    assert row["status"] == "succeeded" and row["task_digest"] == first["task_digest"] and row["progress"] == first["progress"]
    logs = run_cli("task-center", "--root", str(root), "logs", "--id", t["id"], "--json").envelope()["result"]
    assert logs["total"] == len(first["logs"]) and logs["task_digest"] == first["task_digest"]
    assert logs["logs"] == first["logs"]
    a = first["artifacts"][0]
    assert (root / a["path"]).is_file() and _sha_file(root / a["path"]) == a["digest"]
    v = run_cli("task-center", "--root", str(root), "verify", "--id", t["id"], "--json").envelope()["result"]
    assert v["ok"] is True
    tq = _submit(root, kind="ai", content="after restart")["task"]
    assert _call("task-center-show", {"root": str(root), "id": tq["id"]})["status"] == "queued"
    rq = run_cli("task-center", "--root", str(root), "run", "--id", tq["id"], "--confirm", "--reason", "resume queued", "--json").envelope()["result"]["task"]
    assert rq["status"] == "succeeded" and rq["artifacts"][0]["digest"] == _sha_file(root / rq["artifacts"][0]["path"])
    tc = _submit(root, kind="import", title="crash resume", content=json.dumps([{"i": i} for i in range(20)]), pace_ms=1500)["task"]
    proc = _spawn(["task-center", "--root", str(root), "run", "--id", tc["id"], "--confirm", "--reason", "crash me", "--json"])
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            mid = _call("task-center-show", {"root": str(root), "id": tc["id"]})
            if mid["status"] == "running" and mid["progress"]["current"] >= 1:
                break
            time.sleep(0.05)
    finally:
        proc.kill()
        proc.communicate()
    # core.call runs nf-app-core in a child process: the run lock's owner PID is that
    # child, not this Python CLI wrapper. A real crash simulation must kill the lock owner.
    lock = root / "task-center" / "control" / f"{tc['id']}.run.lock"
    assert lock.exists(), "崩溃后应遗留 run lock 供 --resume 演示"
    os.kill(int(lock.read_text(encoding="utf-8").strip()), signal.SIGTERM)
    time.sleep(0.2)
    crashed = _call("task-center-show", {"root": str(root), "id": tc["id"]})
    assert crashed["status"] == "running", crashed["status"]
    assert crashed["progress"]["current"] >= 1
    assert (root / "task-center" / "control" / f"{tc['id']}.run.lock").exists(), "崩溃后应遗留 run lock 供 --resume 演示"
    assert crashed["artifacts"] == []
    rr = run_cli("task-center", "--root", str(root), "run", "--id", tc["id"], "--confirm", "--reason", "takeover", "--json")
    env = rr.envelope()
    assert env["exit"] == 1 and env["error"]["code"] == "NF-TC-007"
    ok = None
    for _ in range(100):
        try:
            ok = _run(root, tc["id"], resume=True)
            break
        except AppError as exc:
            if exc.code != "NF-TC-007":
                raise
            time.sleep(0.05)
    assert ok is not None, "crashed runner PID stayed alive; resume stayed rejected"
    task = ok["task"]
    assert task["status"] == "succeeded" and task["progress"]["current"] == 4
    assert len(task["artifacts"]) == 1 and task["artifacts"][0]["digest"] == _sha_file(root / task["artifacts"][0]["path"])
    assert len(list((root / "task-center" / "artifacts" / tc["id"]).iterdir())) == 1
    assert not (root / "task-center" / "control" / f"{tc['id']}.run.lock").exists()
    assert _call("task-center-verify", {"root": str(root), "id": tc["id"]})["ok"] is True
    assert len(task["logs"]) >= 8
    again = _run(root, tc["id"], resume=True)
    assert again["already"] is True and again["changed"] is False and again["task"]["task_digest"] == task["task_digest"]


# ---------------------------------------------------------------- 10
def test_10_tamper_fail_closed_task_and_events(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    t = _submit(root, kind="import", content=json.dumps([{"a": 1}]))["task"]
    done = _run(root, t["id"])["task"]
    path = root / "task-center" / "tasks" / f"{t['id']}.json"
    orig = path.read_bytes()
    doc = json.loads(orig.decode("utf-8"))
    doc["title"] = "TAMPERED"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    for op, req in (("task-center-show", {"root": str(root), "id": t["id"]}),
                    ("task-center-logs", {"root": str(root), "id": t["id"]}),
                    ("task-center-run", {"root": str(root), "id": t["id"], "confirm": True, "reason": "x"}),
                    ("task-center-cancel", {"root": str(root), "id": t["id"], "confirm": True, "reason": "x"}),
                    ("task-center-retry", {"root": str(root), "id": t["id"], "confirm": True, "reason": "x"})):
        env = core.call(op, req)
        assert env["ok"] is False and env["error"]["code"] == "NF-TC-003", (op, env.get("error"))
    lst = _call("task-center-list", {"root": str(root)})
    assert lst["count"] == 0 and lst["total"] == 0 and len(lst["invalid"]) == 1
    assert lst["invalid"][0]["path"] == f"task-center/tasks/{t['id']}.json" and lst["invalid"][0]["code"] == "NF-TC-003"
    ver = _call("task-center-verify", {"root": str(root), "id": t["id"]})
    assert ver["ok"] is False and any(i["code"] == "NF-TC-030" for i in ver["issues"])
    assert ver["recomputed_task_digest"] != ver["task_digest"]
    path.write_bytes(orig)
    evdir = root / "task-center" / "events" / t["id"]
    evs = sorted(evdir.glob("*.json"))
    ev2 = evs[1]
    ev_orig = ev2.read_bytes()
    evdoc = json.loads(ev_orig.decode("utf-8"))
    evdoc["type"] = "TAMPERED"
    ev2.write_text(json.dumps(evdoc, ensure_ascii=False), encoding="utf-8")
    v2 = _call("task-center-verify", {"root": str(root), "id": t["id"]})
    assert v2["ok"] is False and v2["events_ok"] is False and any(i["code"] == "NF-TC-031" for i in v2["issues"])
    assert _call("task-center-show", {"root": str(root), "id": t["id"]})["task_digest"] == done["task_digest"]
    ev2.write_bytes(ev_orig)
    assert _call("task-center-verify", {"root": str(root), "id": t["id"]})["ok"] is True
    other = root / "task-center" / "tasks" / "tc_ffffffffffffffff.json"
    other.write_bytes(orig)
    lst2 = _call("task-center-list", {"root": str(root)})
    assert lst2["count"] == 1 and len(lst2["invalid"]) == 1 and "tc_ffffffffffffffff" in lst2["invalid"][0]["path"]
    with pytest.raises(AppError) as ei:
        _call("task-center-show", {"root": str(root), "id": "tc_ffffffffffffffff"})
    assert ei.value.code == "NF-TC-003"
    other.unlink()
    with pytest.raises(AppError) as ei2:
        _call("task-center-show", {"root": str(root), "id": "tc_0000000000000000"})
    assert ei2.value.code == "NF-TC-002"


# ---------------------------------------------------------------- 11
def test_11_cli_contract_consent_and_permission_matrix(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    input_file = root / "in.json"
    input_file.write_text(json.dumps([{"a": 1}]), encoding="utf-8")
    r = run_cli("task-center", "--root", str(root), "submit", "--kind", "import", "--input", str(input_file), "--reason", "no confirm", "--json")
    env = r.envelope()
    assert r.returncode == 3 and env["error"]["code"] == "NF-TC-004" and not (root / "task-center").exists()
    r = run_cli("task-center", "--root", str(root), "submit", "--kind", "import", "--input", str(input_file), "--confirm", "--reason", "   ", "--json")
    env = r.envelope()
    assert r.returncode == 3 and env["error"]["code"] == "NF-TC-005" and not (root / "task-center").exists()
    sub = run_cli("task-center", "--root", str(root), "submit", "--kind", "import", "--input", str(input_file), "--confirm", "--reason", "ok", "--json").envelope()["result"]
    tid = sub["task"]["id"]
    for op, req in (("task-center-show", {"root": str(root), "id": tid}),
                    ("task-center-list", {"root": str(root)}),
                    ("task-center-logs", {"root": str(root), "id": tid}),
                    ("task-center-verify", {"root": str(root), "id": tid})):
        env = core.call(op, req)
        assert env["ok"] is True, (op, env.get("error"))
    before = _call("task-center-show", {"root": str(root), "id": tid})
    for op in ("task-center-run", "task-center-cancel", "task-center-retry"):
        env = core.call(op, {"root": str(root), "id": tid, "reason": "r"})
        assert env["ok"] is False and env["error"]["code"] == "NF-TC-004", (op, env.get("error"))
        env = core.call(op, {"root": str(root), "id": tid, "confirm": True, "reason": "  "})
        assert env["ok"] is False and env["error"]["code"] == "NF-TC-005", (op, env.get("error"))
    assert _call("task-center-show", {"root": str(root), "id": tid})["task_digest"] == before["task_digest"]
    assert not (root / "task-center" / "artifacts").exists()
    for req in ({"root": str(root), "kind": "import", "content": "[]", "nope": 1, "confirm": True, "reason": "x"},
                {"root": str(root), "kind": "bogus", "content": "[]", "confirm": True, "reason": "x"},
                {"root": str(root), "kind": "import", "content": "[]", "input": "x.json", "confirm": True, "reason": "x"},
                {"root": str(root), "kind": "import", "confirm": True, "reason": "x"},
                {"root": str(root), "kind": "import", "content": "[]", "pace_ms": -1, "confirm": True, "reason": "x"}):
        env = core.call("task-center-submit", req)
        assert env["ok"] is False and env["error"]["code"] == "NF-TC-001", (req, env.get("error"))
    bad = _submit(root, kind="import", content="not json")["task"]
    rr = run_cli("task-center", "--root", str(root), "run", "--id", bad["id"], "--confirm", "--reason", "bad input", "--json")
    env = rr.envelope()
    assert env["exit"] == 1 and env["error"]["code"] == "NF-TC-102"
    assert env["result"]["task"]["status"] == "failed" and env["result"]["task"]["error"]["step"] == 1
    with pytest.raises(AppError) as ei:
        _call("task-center-show", {"root": str(root), "id": "tc_xyz"})
    assert ei.value.code == "NF-TC-001"
    badc = run_cli("task-center", "--root", str(root), "list", "--status", "bogus", "--json")
    assert badc.returncode == 2 and badc.json()["error"]["code"] == "NF-E-003"


# ---------------------------------------------------------------- 12
def test_12_mcp_registry_parity_and_surface_metadata(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    names = {t["name"] for t in mcp["tools"]}
    ops = ("task-center-submit", "task-center-run", "task-center-cancel", "task-center-retry", "task-center-show", "task-center-list", "task-center-logs", "task-center-verify")
    for op in ops:
        assert op in names and op in {e["name"] for e in reg["entries"]}
    assert mcp["registry_digest"] == reg["registry_digest"]
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    for op in ("task-center-submit", "task-center-run", "task-center-cancel", "task-center-retry"):
        assert caps[op] == "edit"
    for op in ("task-center-show", "task-center-list", "task-center-logs", "task-center-verify"):
        assert op not in caps, f"读 op 不应在能力桶：{op}"
    cli_task = _submit(root, kind="ccos", title="parity", content=json.dumps({"task_id": "p1", "x": 1}), submitted_via="cli")["task"]
    mcp_task = _submit(root, kind="ccos", title="parity-mcp", content=json.dumps({"task_id": "p2", "x": 2}), submitted_via="mcp")["task"]
    lst = _call("task-center-list", {"root": str(root)})
    assert {x["id"] for x in lst["tasks"]} == {cli_task["id"], mcp_task["id"]}
    assert next(x for x in lst["tasks"] if x["id"] == mcp_task["id"])["submitted_via"] == "mcp"
    for t in (cli_task, mcp_task):
        shown = _call("task-center-show", {"root": str(root), "id": t["id"]})
        assert shown["task_digest"] == next(x for x in lst["tasks"] if x["id"] == t["id"])["task_digest"]
        assert _run(root, t["id"])["task"]["status"] == "succeeded"
    for op in ops:
        e = next(x for x in reg["entries"] if x["name"] == op)
        tool = next(t for t in mcp["tools"] if t["name"] == op)
        assert tool["inputSchema"] == e["input_schema"]
        assert tool.get("annotations") == e["annotations"]


# ---------------------------------------------------------------- 13
def test_13_performance_large_input_logs_slicing(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    root.mkdir()
    big = json.dumps([{"id": i, "name": f"row-{i}", "value": i * 3} for i in range(5000)])
    assert len(big) > 200_000
    t0 = time.perf_counter()
    t = _submit(root, kind="import", title="big import", content=big)["task"]
    done = _run(root, t["id"])["task"]
    elapsed = time.perf_counter() - t0
    assert done["status"] == "succeeded" and done["artifacts"][0]["bytes"] > 200_000
    body = json.loads((root / done["artifacts"][0]["path"]).read_text(encoding="utf-8"))
    assert body["count"] == 5000 and body["items"][4999]["id"] == 4999
    perf_results.append(perf_gate.check_samples("v6_58_e2e.elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    full = _call("task-center-logs", {"root": str(root), "id": t["id"], "limit": 1000})
    assert full["count"] == full["total"] and full["truncated"] is False and full["total"] >= 10
    part = _call("task-center-logs", {"root": str(root), "id": t["id"], "limit": 3})
    assert part["count"] == 3 and part["total"] == full["total"] and part["truncated"] is True
    assert part["logs"] == full["logs"][-3:]
    err = _call("task-center-logs", {"root": str(root), "id": t["id"], "level": "error"})
    assert err["count"] == 0 and err["total"] == 0 and err["truncated"] is False
    for i in range(9):
        _submit(root, kind="ai", title=f"bulk {i}", content=f"tiny {i}")
    t1 = time.perf_counter()
    lst = _call("task-center-list", {"root": str(root)})
    show_elapsed = time.perf_counter() - t1
    assert lst["count"] == 10
    perf_results.append(perf_gate.check_samples("v6_58_e2e.show_elapsed.max", budget_ms=5000.0, metric="max", samples_ms=[(show_elapsed) * 1000.0], environment=_perf_env))
    bad = _submit(root, kind="import", content="x" * 500_000)["task"]
    t2 = time.perf_counter()
    r = _run(root, bad["id"])
    assert r["task"]["status"] == "failed" and r["task"]["error"]["code"] == "NF-TC-102"
    perf_results.append(perf_gate.check_samples("v6_58_e2e.elapsed_t2.max", budget_ms=15000.0, metric="max", samples_ms=[(time.perf_counter() - t2) * 1000.0], environment=_perf_env))
    assert r["task"]["artifacts"] == [] and _call("task-center-list", {"root": str(root)})["count"] == 11
    perf_gate.enforce(perf_results)


# ---------------------------------------------------------------- 14
def test_14_regression_surface_matrix_existing_generators_and_plan_sec10():
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py", "scripts/agent_tools.py", "scripts/nf_surface_matrix.py"):
        p = subprocess.run([sys.executable, "-X", "utf8", str(REPO / script), "--check"], cwd=str(REPO),
                           capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, script + " --check 红：" + p.stdout + p.stderr
    env = run_cli("surface-matrix", "verify", "--json").envelope()
    assert env["ok"] is True and env["result"]["ops_total"] == 865
    env2 = run_cli("surface-matrix", "coverage", "--json").envelope()
    cov = env2["result"]
    assert cov["ops_total"] == 865 and cov["by_surface"]["studio"]["present"] == 432
    assert cov["by_surface"]["cli"]["coverage_pct"] == 100.0 and cov["by_surface"]["mcp"]["coverage_pct"] == 100.0
    assert (REPO / "app" / "tests" / "test_v6_57_e2e.py").is_file()
    assert (REPO / "app" / "tests" / "test_v6_56_e2e.py").is_file()
    for stem in ("nf-offline-task-package", "nf-reading-set", "nf-evidence-gap-report", "nf-human-confirmation"):
        assert (SCHEMA_DIR / f"{stem}.schema.json").is_file()
    plan = PLAN.read_text(encoding="utf-8")
    assert "V6-58 结果 / 偏差" in plan
    for tok in ("WinUI 构建", "未跑", "task-center", "NF-TC-", "14 道"):
        assert tok in plan, tok
    p = subprocess.run([sys.executable, "-X", "utf8", "-m", "nf_app", "task-center", "--help"], cwd=str(REPO), env=_cli_env(),
                       capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0 and "task-center" in p.stdout and "submit" in p.stdout and "verify" in p.stdout


# ---------------------------------------------------------------- 15
def test_15_live_runner_resume_is_rejected_by_liveness(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    tr = _submit(root, kind="import", title="live resume", content=json.dumps([{"i": i} for i in range(8)]), pace_ms=1200)["task"]
    proc = _spawn(["task-center", "--root", str(root), "run", "--id", tr["id"], "--confirm", "--reason", "live runner", "--json"])
    try:
        mid = _wait_progress(root, tr["id"], minimum=1, timeout=20)
        assert mid["status"] == "running"
        lock = root / "task-center" / "control" / f"{tr['id']}.run.lock"
        assert lock.exists() and lock.read_text(encoding="utf-8").strip().isdigit()
        r = run_cli("task-center", "--root", str(root), "run", "--id", tr["id"], "--resume", "--confirm", "--reason", "takeover", "--json")
        env = r.envelope()
        assert env["exit"] == 1 and env["error"]["code"] == "NF-TC-007", env
        shown = _call("task-center-show", {"root": str(root), "id": tr["id"]})
        assert shown["status"] == "running"
        assert lock.exists(), "rejected --resume must not delete the live runner's lock"
    finally:
        out, err = proc.communicate(timeout=40)
    assert proc.returncode == 0, (proc.returncode, out[-500:], err[-500:])
    final = _call("task-center-show", {"root": str(root), "id": tr["id"]})
    assert final["status"] == "succeeded"
    assert not (root / "task-center" / "control" / f"{tr['id']}.run.lock").exists()
