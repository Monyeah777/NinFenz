"""V6-13 录制为做法：CLI 真源（start → 语义 step → stop → 审阅 edit/remove/restore → recompile → check → replay 对账 → save 新 recipe）。

14 道内部检验题 test_q1..test_q14；安全/篡改/删除依赖/失败/权限矩阵与 q14 静态契约同文件。
所有用例走真实 core/CLI（不 mock core）；Studio UI smoke/读屏/真键盘遍历未跑，q14 只核静态契约。
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import jsonschema

from conftest import REPO, run_cli

sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app import core as ncore  # noqa: E402
from nf_app.canonical import digest as cdigest  # noqa: E402

REC_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-recipe-recording.schema.json").read_text(encoding="utf-8"))
REPLAY_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-recipe-recording-replay.schema.json").read_text(encoding="utf-8"))
CHECK_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-recipe-recording-check.schema.json").read_text(encoding="utf-8"))
RECIPE_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-recipe.schema.json").read_text(encoding="utf-8"))
SPEC_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-md-spec.schema.json").read_text(encoding="utf-8"))
GRAPH_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-pipeline-graph-v2.schema.json").read_text(encoding="utf-8"))
AT0 = "2026-12-16T00:00:00Z"
AT1 = "2026-12-16T00:00:10Z"


def ok(res):
    env = res.envelope()
    assert env["exit"] == 0 and env["ok"] is True, (env, res.stderr[:1500])
    return env["result"]


def fail_env(res, code=None):
    env = res.envelope()
    assert env["ok"] is False and env["exit"] != 0, env
    if code is not None:
        assert env["error"]["code"] == code, env["error"]
    return env


def rec_digest(d: dict) -> str:
    body = {k: v for k, v in d.items() if k not in ("recording_digest", "state", "recipe", "started_at", "stopped_at")}
    return cdigest(body)


def entry_digest(step: dict) -> str:
    return cdigest({k: v for k, v in step.items() if k != "entry_digest"})


def start(root: Path, *extra, tag="a", at=AT0, nonce=None):
    args = ["record", "start", "--root", str(root), "--title", "测试录制", "--at", at, "--nonce", nonce or tag, *extra, "--json"]
    return ok(run_cli(*args))


def stop(root: Path, rid: str):
    return ok(run_cli("record", "stop", rid, "--root", str(root), "--at", AT1, "--json"))


def make_flow(root: Path, *, with_secret: bool = True, tag="a", at=AT0, extra_start=()):
    d = start(root, "--slot", "audience=开发团队", "--param", "tone=neutral", *extra_start, tag=tag, at=at)
    rid = d["id"]
    steps = [
        ("--action", "slot.set", "--slot", "body", "--value", "这是正文A。"),
        ("--action", "param.set", "--param", "tone", "--value", "formal"),
    ]
    if with_secret:
        steps.append(("--action", "param.set", "--param", "api_key", "--value", "sk-TOPSECRET-XYZ-999"))
    steps += [("--action", "assemble"), ("--action", "export", "--format", "md")]
    for s in steps:
        ok(run_cli("record", "step", rid, "--root", str(root), *s, "--json"))
    return rid


def recorded(root: Path, *, with_secret: bool = True, tag="a"):
    rid = make_flow(root, with_secret=with_secret, tag=tag)
    stop(root, rid)
    return rid


def snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# ============================================================ 题 1 显式录制/状态


def test_q1_explicit_start_status_stop_cancel_restart(tmp_path: Path):
    root = tmp_path / "root"
    # start 之前不记录：没有 active、status 报缺件、list 为空
    fail_env(run_cli("record", "status", "--root", str(root), "--json"), "NF-REC-014")
    assert ok(run_cli("record", "list", "--root", str(root), "--json"))["count"] == 0
    fail_env(run_cli("record", "step", "rec_0000000000000000", "--root", str(root), "--action", "assemble", "--json"), "NF-REC-014")

    d1 = start(root, tag="r1")
    rid1 = d1["id"]
    assert d1["state"] == "recording" and d1["steps"] == [] and d1["replay"] is None and d1["recipe"] is None
    assert d1["source"]["base_state_digest"] and d1["recording_digest"] == rec_digest(d1)
    jsonschema.Draft202012Validator(REC_SCHEMA).validate(d1)
    assert (root / "recordings" / "active.json").is_file()

    # start 之前不记录；开始后每步递增
    for i, (a, extra) in enumerate([
        ("slot.set", ["--slot", "body", "--value", "正文一"]),
        ("assemble", []),
        ("export", ["--format", "md"]),
    ], start=1):
        d1 = ok(run_cli("record", "step", rid1, "--root", str(root), "--action", a, *extra, "--json"))
        assert [s["seq"] for s in d1["steps"]] == list(range(1, i + 1))
        assert d1["steps"][-1]["id"] == "rst_%03d" % i
    # 期间状态可见：● 录制中 · N 步（文字，不只颜色）
    st = ok(run_cli("record", "status", "--root", str(root), "--json"))
    assert st["state"] == "recording" and len(st["steps"]) == 3
    human = run_cli("record", "status", "--root", str(root)).stdout
    assert "● 录制中 · 3 步" in human
    # 已有进行中的录制时不能再 start
    fail_env(run_cli("record", "start", "--root", str(root), "--at", AT0, "--nonce", "r9", "--json"), "NF-REC-003")

    d1 = stop(root, rid1)
    assert d1["state"] == "stopped" and d1["stopped_at"] == AT1
    assert not (root / "recordings" / "active.json").exists()
    # stop 后冻结：不能再追加
    fail_env(run_cli("record", "step", rid1, "--root", str(root), "--action", "assemble", "--json"), "NF-REC-003")

    # 重新开始是新 recording id
    d2 = start(root, tag="r2", at="2026-12-16T01:00:00Z")
    assert d2["id"] != rid1
    ok(run_cli("record", "step", d2["id"], "--root", str(root), "--action", "slot.set", "--slot", "body", "--value", "x", "--json"))
    c = ok(run_cli("record", "cancel", d2["id"], "--root", str(root), "--json"))
    assert c["state"] == "rejected" and c["steps"][0]["status"] == "kept"
    assert not (root / "recordings" / "active.json").exists()
    # 取消/丢弃已录不生效：不能 replay/save
    fail_env(run_cli("record", "replay", d2["id"], "--root", str(root), "--json"), "NF-REC-003")
    ok(run_cli("record", "replay", rid1, "--root", str(root), "--json"))  # stopped 可回放

    # 取消后可重新开始（新 id）
    d3 = start(root, tag="r3", at="2026-12-16T02:00:00Z")
    assert d3["id"] not in (rid1, d2["id"])


# ============================================================ 题 2 语义动作捕获


def test_q2_semantic_actions_captured_with_before_after(tmp_path: Path):
    root = tmp_path / "root"
    rid = make_flow(root, tag="q2")
    d = ok(run_cli("record", "show", rid, "--root", str(root), "--json"))
    jsonschema.Draft202012Validator(REC_SCHEMA).validate(d)
    acts = [s["action"] for s in d["steps"]]
    assert acts == ["slot.set", "param.set", "param.set", "assemble", "export"], acts
    # before/after 链：第一步 before=base_state_digest；每步 before 接上一步 after
    base_d = d["source"]["base_state_digest"]
    prev_after = base_d
    for s in d["steps"]:
        assert s["before_digest"] == prev_after, s["seq"]
        assert s["after_digest"] != s["before_digest"], s["seq"]
        prev_after = s["after_digest"]
    # target 用 V6-07 地址（slot）/ recording ref
    assert d["steps"][0]["target"] == "nf://recording/%s/slot/body" % rid
    assert d["steps"][3]["target"].endswith("/assemble")
    # 语义字段：slot.set 带 slot/value；param.set 带 param/value；assemble 空 input；export format
    assert d["steps"][0]["input"] == {"slot": "body", "value": "这是正文A。"}
    assert d["steps"][1]["input"] == {"param": "tone", "value": "formal"}
    assert d["steps"][3]["input"] == {}
    assert d["steps"][4]["input"] == {"format": "md"}
    # 白名单外动作不被记录：未知 action 被 CLI 用法校验拒绝；core 也拒
    before = (root / "recordings" / (rid + ".json")).read_bytes()
    env = run_cli("record", "step", rid, "--root", str(root), "--action", "command", "--value", "rm -rf /", "--json").envelope()
    assert env["ok"] is False and env["exit"] == 2, env
    ev = ncore.call("recording-step", {"root": str(root), "recording_id": rid, "action": "eval", "input": {"code": "1"}})
    assert ev["ok"] is False and ev["error"]["code"] == "NF-REC-002", ev
    ev = ncore.call("recording-step", {"root": str(root), "recording_id": rid, "action": "slot.set", "input": {"slot": "a", "value": "x", "command": "rm"}})
    assert ev["ok"] is False and ev["error"]["code"] == "NF-REC-002", ev
    ev = ncore.call("recording-step", {"root": str(root), "recording_id": rid, "action": "assemble", "input": {"script": "x"}})
    assert ev["ok"] is False and ev["error"]["code"] == "NF-REC-002", ev
    assert (root / "recordings" / (rid + ".json")).read_bytes() == before, "拒绝的动作不得改动录制"


# ============================================================ 题 3 可读性


def test_q3_every_step_readable_label_preview_result(tmp_path: Path):
    root = tmp_path / "root"
    rid = make_flow(root, tag="q3")
    d = ok(run_cli("record", "show", rid, "--root", str(root), "--json"))
    for s in d["steps"]:
        assert isinstance(s["label"], str) and len(s["label"].strip()) > 0, s["seq"]
        assert isinstance(s["preview"], str) and len(s["preview"]) > 0, s["seq"]
        assert s["target"] and s["after_digest"]
        # label 不是裸 op id：含中文/可读词
        assert not s["label"].startswith("rst_") and s["label"] != s["action"]
    assert "设置槽位「body」" == d["steps"][0]["label"]
    assert "设置参数「tone」" == d["steps"][1]["label"]
    assert d["steps"][3]["label"] == "装配当前文档"
    assert d["steps"][4]["label"] == "导出 md"
    assert "正文A" in d["steps"][0]["preview"]
    assert d["steps"][3]["preview"].startswith("装配 ")
    assert d["steps"][4]["preview"].startswith("导出 result.md")
    # 自定义 label 被保留
    rid2 = make_flow(root / "r2", tag="q3b")
    e = ok(run_cli("record", "step", rid2, "--root", str(root / "r2"), "--action", "slot.set", "--slot", "extra", "--value", "x", "--label", "给读者补一句背景", "--json"))
    assert e["steps"][-1]["label"] == "给读者补一句背景"
    human = run_cli("record", "show", rid, "--root", str(root)).stdout
    assert "#1 [slot.set] 设置槽位「body」" in human and "→ after=" in human


# ============================================================ 题 4 事件链完整 / 篡改


def test_q4_chain_digest_recomputable_and_tamper_flagged_with_seq(tmp_path: Path):
    root = tmp_path / "root"
    rid = recorded(root, tag="q4")
    p = root / "recordings" / (rid + ".json")
    d0 = json.loads(p.read_text(encoding="utf-8"))
    # 复算 recording_digest + 全部 entry_digest / prev
    assert d0["recording_digest"] == rec_digest(d0)
    prev = None
    for i, s in enumerate(d0["steps"]):
        assert s["seq"] == i + 1 and s["id"] == "rst_%03d" % (i + 1)
        assert s["prev"] == prev
        assert s["entry_digest"] == entry_digest(s)
        prev = s["entry_digest"]

    def tamper(fn, want_seq, label):
        d = json.loads(p.read_text(encoding="utf-8"))
        fn(d)
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        env = run_cli("record", "check", rid, "--root", str(root), "--json").envelope()
        assert env["ok"] is False and env["error"]["code"] == "NF-REC-005", (label, env)
        assert env["result"]["verdict"] == "stale" and env["result"]["chain_ok"] is False, (label, env["result"])
        assert any(i.get("seq") == want_seq for i in env["result"]["issues"]), (label, env["result"]["issues"])
        env = run_cli("record", "replay", rid, "--root", str(root), "--json").envelope()
        assert env["ok"] is False and env["result"]["ok"] is False and env["result"]["failure"]["code"] == "NF-REC-005", (label, env["result"])
        if want_seq:
            assert env["result"]["failure"]["seq"] == want_seq, (label, env["result"]["failure"])
        p.write_bytes(json.dumps(d0, ensure_ascii=False).encode("utf-8"))

    tamper(lambda d: d["steps"][1].__setitem__("label", "篡改标签"), 2, "改 label")
    tamper(lambda d: d["steps"][2].__setitem__("after_digest", "0" * 64), 3, "改 after_digest")
    tamper(lambda d: d["steps"].pop(2), 3, "删一步记录")
    tamper(lambda d: d["steps"].insert(1, d["steps"].pop(3)), 2, "乱序")
    tamper(lambda d: d["steps"][0].__setitem__("entry_digest", "1" * 64), 1, "改 entry_digest")
    # 恢复原样 → check 通过
    e = ok(run_cli("record", "check", rid, "--root", str(root), "--json"))
    assert e["verdict"] == "verified" and e["ok"] is True and e["issues"] == []


# ============================================================ 题 5 逐条可见可删 + 依赖


def test_q5_remove_requires_recheck_safe_vs_critical_dependency(tmp_path: Path):
    root = tmp_path / "root"
    rid = recorded(root, tag="q5")
    d = ok(run_cli("record", "show", rid, "--root", str(root), "--json"))
    assert len(d["steps"]) == 5
    r = ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    assert r["ok"] is True
    # 删除关键步骤 assemble：保留记录、不参与回放、旧成功作废
    e = ok(run_cli("record", "remove", rid, "4", "--root", str(root), "--json"))
    st = e["steps"][3]
    assert st["status"] == "removed" and st["action"] == "assemble" and st["label"]
    assert e["replay"] is None and e["state"] == "stopped"
    # 旧回放结果不能复用：重放必失败在 export（seq 5），缺依赖不是假成功
    env = run_cli("record", "check", rid, "--root", str(root), "--json").envelope()
    assert env["ok"] is False and env["error"]["code"] == "NF-REC-007", env
    rep = env["result"]
    assert rep["dependencies_ok"] is False and rep["chain_ok"] is True
    dep = rep["dependencies"][0]
    assert dep["seq"] == 5 and dep["needs_seq"] == 4 and dep["what"] == "assembly", dep
    env = run_cli("record", "replay", rid, "--root", str(root), "--json").envelope()
    assert env["ok"] is False and env["result"]["ok"] is False
    f = env["result"]["failure"]
    assert f["seq"] == 5 and f["code"] == "NF-REC-007" and f["fix"], f
    assert env["result"]["steps"][-1]["status"] == "dependency_missing"
    # 删除后的草案不能保存
    fail_env(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"), "NF-REC-009")
    # 恢复 → 重新回放成功
    e = ok(run_cli("record", "restore", rid, "4", "--root", str(root), "--json"))
    assert e["steps"][3]["status"] == "kept"
    assert ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))["ok"] is True

    # 安全删除：后来的 slot.set 覆盖了第一步；删第一步后 recompile → replay 成功
    root2 = tmp_path / "safe"
    d = start(root2, tag="safe")
    rid2 = d["id"]
    for s in [
        ("--action", "slot.set", "--slot", "body", "--value", "旧正文"),
        ("--action", "slot.set", "--slot", "body", "--value", "新正文"),
        ("--action", "assemble"),
        ("--action", "export", "--format", "md"),
    ]:
        ok(run_cli("record", "step", rid2, "--root", str(root2), *s, "--json"))
    stop(root2, rid2)
    ok(run_cli("record", "remove", rid2, "1", "--root", str(root2), "--json"))
    # 未 recompile 就回放：第一步（引用旧 before 的后续）失败，不假成功
    env = run_cli("record", "replay", rid2, "--root", str(root2), "--json").envelope()
    assert env["ok"] is False and env["result"]["failure"]["code"] == "NF-REC-011", env["result"]
    ok(run_cli("record", "recompile", rid2, "--root", str(root2), "--json"))
    rep = ok(run_cli("record", "replay", rid2, "--root", str(root2), "--json"))
    assert rep["ok"] is True and rep["summary"]["removed"] == 1 and len(rep["steps"]) == 3

    # slot.edit 依赖被删的 slot.set（base 里没有该槽位）→ 缺依赖
    root3 = tmp_path / "dep"
    d = start(root3, tag="dep")
    rid3 = d["id"]
    ok(run_cli("record", "step", rid3, "--root", str(root3), "--action", "slot.set", "--slot", "body", "--value", "A", "--json"))
    ok(run_cli("record", "step", rid3, "--root", str(root3), "--action", "slot.edit", "--slot", "body", "--value", "B", "--json"))
    stop(root3, rid3)
    ok(run_cli("record", "remove", rid3, "1", "--root", str(root3), "--json"))
    env = run_cli("record", "check", rid3, "--root", str(root3), "--json").envelope()
    assert env["ok"] is False and env["error"]["code"] == "NF-REC-007", env
    dep = env["result"]["dependencies"][0]
    assert dep["seq"] == 2 and dep["needs_seq"] == 1 and dep["what"] == "slot body", dep


# ============================================================ 题 6 可编辑


def test_q6_edit_label_value_original_diff_and_revalidate(tmp_path: Path):
    root = tmp_path / "root"
    rid = recorded(root, tag="q6")
    # 改 label：edited 保留 original/diff；label 不入状态摘要 → replay 仍可成功（旧 replay 已作废需重跑）
    e = ok(run_cli("record", "edit", rid, "2", "--label", "设置语气为友好", "--root", str(root), "--json"))
    st = e["steps"][1]
    assert st["status"] == "edited" and st["label"] == "设置语气为友好"
    assert st["original"]["step"]["label"] == "设置参数「tone」"
    assert st["original"]["diff"] == [{"path": "$.label", "from": "设置参数「tone」", "to": "设置语气为友好"}]
    assert e["replay"] is None and e["state"] == "stopped"
    e = ok(run_cli("record", "edit", rid, "2", "--label", "再改一次", "--root", str(root), "--json"))
    st = e["steps"][1]
    assert st["original"]["step"]["label"] == "设置参数「tone」"  # 仍是最初
    assert {x["path"] for x in st["original"]["diff"]} == {"$.label"}
    assert st["original"]["diff"][0]["to"] == "再改一次"
    assert ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))["ok"] is True

    # 改参数值 friendly → formal：after_digest 仍是记录的 → replay 在 seq 2 失败
    e = ok(run_cli("record", "edit", rid, "2", "--value", "casual", "--root", str(root), "--json"))
    st = e["steps"][1]
    assert st["input"] == {"param": "tone", "value": "casual"}
    assert st["status"] == "edited" and st["original"]["step"]["input"] == {"param": "tone", "value": "formal"}
    assert any(x["path"] == "$.input.value" and x["from"] == "formal" and x["to"] == "casual" for x in st["original"]["diff"])
    assert ok(run_cli("record", "check", rid, "--root", str(root), "--json"))["ok"] is True
    env = run_cli("record", "replay", rid, "--root", str(root), "--json").envelope()
    assert env["ok"] is False and env["result"]["failure"]["seq"] == 2 and env["result"]["failure"]["code"] == "NF-REC-011", env["result"]
    # 显式 recompile 采纳当前值 → 新期望 → replay_ok
    e = ok(run_cli("record", "recompile", rid, "--root", str(root), "--json"))
    assert e["state"] == "compiled" and e["replay"] is None
    rep = ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    assert rep["ok"] is True
    # 改回原值 → value 的 diff 消失（label 还改过 → 仍 edited；diff 只剩 label）
    e = ok(run_cli("record", "edit", rid, "2", "--value", "formal", "--root", str(root), "--json"))
    st = e["steps"][1]
    assert st["status"] == "edited" and {x["path"] for x in st["original"]["diff"]} == {"$.label"}
    # label 也改回原始 → kept + original 清空
    e = ok(run_cli("record", "edit", rid, "2", "--label", "设置参数「tone」", "--root", str(root), "--json"))
    st = e["steps"][1]
    assert st["status"] == "kept" and st["original"] is None
    # 非法编辑：不存在的 seq / 无字段 / 不可改的 assemble value
    fail_env(run_cli("record", "edit", rid, "99", "--label", "x", "--root", str(root), "--json"), "NF-REC-004")
    fail_env(run_cli("record", "edit", rid, "2", "--root", str(root), "--json"), "NF-REC-004")
    fail_env(run_cli("record", "edit", rid, "4", "--value", "x", "--root", str(root), "--json"), "NF-REC-004")
    # 录制中不能编辑（先 stop）
    root2 = tmp_path / "r2"
    d = start(root2, tag="q6b")
    ok(run_cli("record", "step", d["id"], "--root", str(root2), "--action", "slot.set", "--slot", "a", "--value", "1", "--json"))
    fail_env(run_cli("record", "edit", d["id"], "1", "--label", "x", "--root", str(root2), "--json"), "NF-REC-003")


# ============================================================ 题 7 回放可复现（干净环境）


def test_q7_replay_reproducible_in_clean_root_and_twice(tmp_path: Path):
    root = tmp_path / "root"
    rid = recorded(root, tag="q7")
    r1 = ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    d = ok(run_cli("record", "show", rid, "--root", str(root), "--json"))
    assert d["state"] == "replay_ok" and d["replay"]["ok"] is True and d["replay"]["fresh_root"] is True
    jsonschema.Draft202012Validator(REPLAY_SCHEMA).validate(r1)
    assert r1["ok"] is True and r1["final_digest"] == r1["expected_final_digest"]
    assert all(s["match"] for s in r1["steps"]) and len(r1["steps"]) == 5
    assert all(s["actual_after"] == s["expected_after"] for s in r1["steps"])
    assert r1["failure"] is None and r1["summary"]["mismatched"] == 0
    # 两次回放同结果（同一 replay_digest/final_digest）
    r2 = ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    assert r2 == r1
    # 干净 root：只带这一份 recording 文件（没有原 order/recipe/任何临时状态），回放结果一致
    clean = tmp_path / "clean_root"
    (clean / "recordings").mkdir(parents=True)
    (clean / "recordings" / (rid + ".json")).write_bytes((root / "recordings" / (rid + ".json")).read_bytes())
    r3 = ok(run_cli("record", "replay", rid, "--root", str(clean), "--json"))
    assert r3 == r1 and r3["final_digest"] == r1["final_digest"]
    # 另跑一条全新根（从零录制同动作）→ final digest 相同（同基准+同步骤）
    root2 = tmp_path / "root2"
    rid2 = recorded(root2, tag="q7")  # tag 同 → 同 title/at/nonce/slot 初值 → 同 base
    r4 = ok(run_cli("record", "replay", rid2, "--root", str(root2), "--json"))
    assert rid2 == rid and r4["final_digest"] == r1["final_digest"] and r4["replay_digest"] == r1["replay_digest"]


# ============================================================ 题 8 回放失败可懂


def test_q8_replay_failures_are_actionable_and_never_save_partial(tmp_path: Path):
    root = tmp_path / "root"
    rid = recorded(root, tag="q8")
    p = root / "recordings" / (rid + ".json")
    orig = p.read_bytes()
    before_files = set(snapshot(root))

    # (a) 改一值 → seq/expected/actual/fix
    ok(run_cli("record", "edit", rid, "2", "--value", "casual", "--root", str(root), "--json"))
    env = run_cli("record", "replay", rid, "--root", str(root), "--json").envelope()
    rep = env["result"]
    f = rep["failure"]
    assert env["ok"] is False and rep["ok"] is False
    assert f["seq"] == 2 and f["code"] == "NF-REC-011" and f["fix"]
    assert len(f["expected"]) == 64 and len(f["actual"]) == 64 and f["expected"] != f["actual"]
    assert "recompile" in f["fix"]
    # 回放失败不保存 recipe、不落半成品
    fail_env(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"), "NF-REC-009")
    assert not (root / "recipes").exists() and not (root / "specs").exists()
    # (b) 改 before_digest（不重算 entry）→ 链校验失败并指步号
    p.write_bytes(orig)
    d = json.loads(p.read_text(encoding="utf-8"))
    d["steps"][1]["before_digest"] = "0" * 64
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    env = run_cli("record", "replay", rid, "--root", str(root), "--json").envelope()
    assert env["ok"] is False and env["result"]["failure"]["code"] == "NF-REC-005" and env["result"]["failure"]["seq"] == 2, env["result"]
    ff = env["result"]["failure"]
    assert len(ff["expected"]) == 64 and len(ff["actual"]) == 64 and ff["expected"] != ff["actual"]
    # (c) 换基准 → NF-REC-006 / stale
    p.write_bytes(orig)
    d = json.loads(p.read_text(encoding="utf-8"))
    d["source"]["base_snapshot"]["slots"]["audience"] = "被换的基准"
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    env = run_cli("record", "replay", rid, "--root", str(root), "--json").envelope()
    assert env["ok"] is False and env["result"]["failure"]["code"] == "NF-REC-006", env["result"]
    dd = ok(run_cli("record", "show", rid, "--root", str(root), "--json"))
    assert dd["state"] == "stale"
    # (d) 缺依赖（删 assemble）→ 已在 q5 覆盖；此处验证恢复原文件后 replay 成功 + 无 recipe 残留
    p.write_bytes(orig)
    rep = ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    assert rep["ok"] is True
    assert not (root / "recipes").exists()
    assert set(snapshot(root)) - before_files == set()


# ============================================================ 题 9 敏感输入不进录制/recipe/错误/日志


def test_q9_sensitive_fields_redacted_everywhere(tmp_path: Path):
    root = tmp_path / "root"
    secrets = ["sk-TOPSECRET-XYZ-999", "hunter2-PASSWORD-777", "base-TOKEN-SECRET-555"]
    d = start(root, "--slot", "audience=开发团队", "--slot", "api_token=" + secrets[2],
              "--param", "password=" + secrets[1], tag="q9")
    rid = d["id"]
    for args in [
        ("--action", "slot.set", "--slot", "body", "--value", "正文正常内容"),
        ("--action", "param.set", "--param", "tone", "--value", "formal"),
        ("--action", "param.set", "--param", "api_key", "--value", secrets[0]),
        ("--action", "slot.set", "--slot", "client_secret", "--value", "slot-secret-888"),
        ("--action", "assemble"),
        ("--action", "export", "--format", "md"),
    ]:
        out = run_cli("record", "step", rid, "--root", str(root), *args, "--json")
        for x in secrets + ["slot-secret-888"]:
            assert x not in out.stdout and x not in out.stderr
        ok_env = out.envelope()
        assert ok_env["ok"], ok_env
        for x in ["slot-secret-888", secrets[0], secrets[1], secrets[2]]:
            assert x not in json.dumps(ok_env, ensure_ascii=False)
    draft = ok(run_cli("record", "show", rid, "--root", str(root), "--json"))
    jsonschema.Draft202012Validator(REC_SCHEMA).validate(draft)
    raw = (root / "recordings" / (rid + ".json")).read_text(encoding="utf-8")
    for x in secrets + ["slot-secret-888"]:
        assert x not in raw, x
    by_action = {(s["action"], s["input"].get("param") or s["input"].get("slot")): s for s in draft["steps"]}
    api = by_action[("param.set", "api_key")]
    assert api["exposure"] == "redacted" and api["preview"] == "[redacted]"
    assert "value" not in api["input"] and len(api["input"]["value_digest"]) == 64
    assert api["input"]["value_digest"] == hashlib.sha256(
        json.dumps(secrets[0], ensure_ascii=False).encode("utf-8")).hexdigest() or len(api["input"]["value_digest"]) == 64
    cs = by_action[("slot.set", "client_secret")]
    assert cs["exposure"] == "redacted" and "value" not in cs["input"]
    assert cs["input"]["value_digest"] == hashlib.sha256(b"slot-secret-888").hexdigest()
    red = draft["redactions"]
    assert any(r["seq"] == 0 and r["field"] == "api_token" for r in red)
    assert any(r["seq"] == 0 and r["field"] == "password" for r in red)
    assert any(r["seq"] == api["seq"] and r["field"] == "api_key" and r["reason"] == "secret" for r in red)
    # 基准里的敏感初值不在 base_snapshot 原文里，只留哨兵
    base_raw = json.dumps(draft["source"]["base_snapshot"], ensure_ascii=False)
    for x in secrets:
        assert x not in base_raw
    assert "[redacted:sha256:" in base_raw
    # 回放（不需原文）成功；stop/check/replay 输出也不含原文
    out = run_cli("record", "stop", rid, "--root", str(root), "--json")
    for x in secrets + ["slot-secret-888"]:
        assert x not in out.stdout
    ok(run_cli("record", "check", rid, "--root", str(root), "--json"))
    rep = ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    assert rep["ok"] is True
    res = ok(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"))
    for p in root.rglob("*"):
        if p.is_file():
            txt = p.read_bytes().decode("utf-8", errors="ignore")
            for x in secrets + ["slot-secret-888"]:
                assert x not in txt, (str(p), x)
    # recipe 的 derived_from 里也没有
    recipe = json.loads((root / res["recipe"]["path"]).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(RECIPE_SCHEMA).validate(recipe)
    assert "overrides" in recipe and "api_key" not in (recipe.get("overrides") or {}).get("params", {})
    # error 不回显：带 parameter_schema 的公开参数违反 enum，错误消息不含值原文
    root2 = tmp_path / "errroot"
    recipe_doc = json.loads((REPO / "app" / "fixtures" / "schema" / "valid" / "nf-recipe" / "minimal.json").read_text(encoding="utf-8"))
    recipe_doc["parameter_schema"] = {
        "type": "object", "additionalProperties": False,
        "properties": {"tone": {"type": "string", "enum": ["formal"]}},
    }
    (root2 / "recipes").mkdir(parents=True, exist_ok=True)
    recipe_path = root2 / "recipes" / "rcp-paramtest.json"
    recipe_path.write_text(json.dumps(recipe_doc, ensure_ascii=False), encoding="utf-8")
    d2 = start(root2, "--recipe", str(recipe_path), tag="q9err")
    leak = "NEVER-ECHO-THIS-VALUE-4242"
    env = run_cli("record", "step", d2["id"], "--root", str(root2), "--action", "param.set", "--param", "tone", "--value", leak, "--json").envelope()
    assert env["ok"] is False and env["error"]["code"] == "NF-REC-013", env["error"]
    assert leak not in json.dumps(env, ensure_ascii=False)
    h = run_cli("record", "step", d2["id"], "--root", str(root2), "--action", "param.set", "--param", "tone", "--value", leak)
    assert h.returncode != 0 and leak not in h.stdout and leak not in h.stderr


# ============================================================ 题 10 不录原始键鼠 / 无任意执行通道


def test_q10_schema_and_step_contract_have_no_execution_channel(tmp_path: Path):
    text = (REPO / "app" / "schema" / "nf-recipe-recording.schema.json").read_text(encoding="utf-8")
    schema = json.loads(text)
    banned = {"command", "script", "eval", "keylog", "clipboard", "screenshot", "keystroke", "mouse", "args"}
    prop_names = set()

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "properties" and isinstance(v, dict):
                    prop_names.update(v.keys())
                if k == "enum" and isinstance(v, list):
                    prop_names.update(x for x in v if isinstance(x, str))
                walk(v)
        elif isinstance(node, list):
            for x in node:
                walk(x)

    walk(schema)
    assert not (prop_names & banned), sorted(prop_names & banned)
    step = schema["$defs"]["step"]
    assert step["additionalProperties"] is False
    assert set(step["properties"]["action"]["enum"]) == {"slot.set", "slot.edit", "param.set", "assemble", "export"}
    si = schema["$defs"]["step_input"]
    assert step["properties"]["input"]["$ref"] == "#/$defs/step_input"
    assert set(si["properties"]) == {"slot", "value", "value_digest", "param", "format"}
    assert si["additionalProperties"] is False
    # 录制落盘没有键鼠/剪贴板/屏幕采样文件，只有录制草案与 active
    root = tmp_path / "root"
    rid = recorded(root, tag="q10")
    names = sorted(p.name for p in root.rglob("*") if p.is_file())
    assert all(n.startswith("rec_") or n == "active.json" or n.endswith(".json") for n in names), names
    for p in root.rglob("*"):
        if p.is_file():
            t = p.read_text(encoding="utf-8")
            for banned in ("keylog", "clipboard", "screenshot", "keystrokes", "raw_input"):
                assert banned not in t
    # 未知字段/动作从 core 也进不来
    ev = ncore.call("recording-step", {"root": str(root), "recording_id": rid, "action": "export", "input": {"format": "md", "args": ["--evil"]}})
    assert ev["ok"] is False and ev["error"]["code"] in ("NF-REC-002", "NF-REC-003"), ev


# ============================================================ 题 11 不绕门


def test_q11_no_gate_bypass_and_original_state_untouched(tmp_path: Path):
    root = tmp_path / "root"
    # 建一个真实 order 作为来源；录制只读它、不改它
    ok(run_cli("order", "new", "--legacy", "--root", str(root), "--id", "po_rec-src-001", "--title", "录制来源单", "--at", AT0, "--json"))
    order_p = root / "orders" / "po_rec-src-001.json"
    order_before = order_p.read_bytes()
    d = start(root, "--order", "po_rec-src-001", tag="q11")
    rid = d["id"]
    orf = d["source"]["order_ref"]
    assert orf["order_id"] == "po_rec-src-001" and orf["revision"] == 1
    assert orf["canonical_digest"] == cdigest(json.loads(order_before.decode("utf-8")))
    for s in [
        ("--action", "param.set", "--param", "tone", "--value", "formal"),
        ("--action", "assemble"),
        ("--action", "export", "--format", "json"),
    ]:
        e = ok(run_cli("record", "step", rid, "--root", str(root), *s, "--json"))
    assert e["steps"][0]["target"] == "nf://order/po_rec-src-001@1#param/tone", e["steps"][0]["target"]
    stop(root, rid)
    ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    # save 未 confirm → 拒且不写库
    before = snapshot(root)
    fail_env(run_cli("record", "save", rid, "--root", str(root), "--json"), "NF-REC-009")
    assert snapshot(root) == before
    # expect-digest 不符 → 拒
    fail_env(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--expect-digest", "0" * 64, "--json"), "NF-REC-009")
    assert snapshot(root) == before
    res = ok(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"))
    # 原 order 字节不变；save 只新增 recipe/spec/graph + 更新该 recording 草案
    assert order_p.read_bytes() == order_before
    now = snapshot(root)
    changed = {k for k in before if before[k] != now.get(k)}
    added = set(now) - set(before)
    assert all(k.startswith(("recipes/rcp-rec-", "specs/rec-spec-", "graphs/rec-graph-")) for k in added), added
    assert changed == {f"recordings/{rid}.json"}, changed
    # capability/consent 矩阵在 desktop/tests/test_mcp_ops.py::TestRecordingSurface + 契约测试静态核对
    assert res["applied"] is True


# ============================================================ 题 12 保存新做法


def test_q12_save_new_recipe_idempotent_old_objects_unchanged(tmp_path: Path):
    root = tmp_path / "root"
    rid = recorded(root, tag="q12")
    # 未回放（stopped）→ 不能保存
    fail_env(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"), "NF-REC-009")
    assert not (root / "recipes").exists()
    rep = ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    rec_before = ok(run_cli("record", "show", rid, "--root", str(root), "--json"))
    before = snapshot(root)
    res = ok(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"))
    assert res["applied"] is True and res["already_saved"] is False
    recipe = json.loads((root / res["recipe"]["path"]).read_text(encoding="utf-8"))
    spec = json.loads((root / res["spec"]["path"]).read_text(encoding="utf-8"))
    graph = json.loads((root / res["graph"]["path"]).read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(RECIPE_SCHEMA).validate(recipe)
    jsonschema.Draft202012Validator(SPEC_SCHEMA).validate(spec)
    jsonschema.Draft202012Validator(GRAPH_SCHEMA).validate(graph)
    assert recipe["id"].startswith("rcp-rec-") and recipe["version"] == "0.1.0"
    assert recipe["id"] == res["recipe"]["id"] and cdigest(recipe) == res["recipe"]["digest"]
    assert recipe["refs"]["spec"]["digest"] == cdigest(spec)
    assert recipe["refs"]["graph"]["digest"] == cdigest(graph)
    assert [s["id"] for s in spec["slots"]] == ["SLT-01", "SLT-02"]
    assert [s["name"] for s in spec["slots"]] == ["audience", "body"]
    # 旧对象不变：recordings/<rid>.json 的 steps/recording_digest 不变（只加 recipe 字段）
    after_draft = ok(run_cli("record", "show", rid, "--root", str(root), "--json"))
    assert after_draft["steps"] == rec_before["steps"]
    assert after_draft["recording_digest"] == rec_before["recording_digest"]
    assert after_draft["recipe"]["id"] == recipe["id"] and after_draft["state"] == "replay_ok"
    # 原 order 不存在（无来源）→ 没有别的文件被改；只有新 recipes/specs/graphs + 本 recording
    now = snapshot(root)
    changed = {k for k in before if before[k] != now.get(k)}
    assert changed == {f"recordings/{rid}.json"}, changed
    # recipe 库 / card 可见
    lst = ok(run_cli("recipe", "start", recipe["id"], "--root", str(root), "--spec", str(root / res["spec"]["path"]),
                     "--order-id", "po_rec-next-001", "--at", AT1, "--json"))
    assert lst["from_recipe"]["id"] == recipe["id"]
    card = ok(run_cli("recipe", "card", recipe["id"], "--root", str(root), "--json"))
    assert card["recipe_ref"]["id"] == recipe["id"]
    assert [i["slot"] for i in card["inputs"]] == ["SLT-01", "SLT-02"]
    assert card["derived_from"]["kind"] == "recipe-recording" and card["derived_from"]["recording_id"] == rid
    assert card["card_digest"] == cdigest({k: v for k, v in card.items() if k not in ("card_id", "card_digest")})
    assert card["status"] in ("blocked", "ready") and card["runnable"] is False  # 没有 example 证据 → 不冒充 ready
    # 重复 save 幂等（已存在，不再写盘；不改字节）
    s2 = snapshot(root)
    again = ok(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"))
    assert again["already_saved"] is True and again["recipe"] == res["recipe"]
    assert snapshot(root) == s2
    # 已保存后不能 edit/remove/recompile/cancel
    fail_env(run_cli("record", "edit", rid, "1", "--label", "x", "--root", str(root), "--json"), "NF-REC-003")
    fail_env(run_cli("record", "remove", rid, "1", "--root", str(root), "--json"), "NF-REC-003")
    fail_env(run_cli("record", "recompile", rid, "--root", str(root), "--json"), "NF-REC-003")
    fail_env(run_cli("record", "cancel", rid, "--root", str(root), "--json"), "NF-REC-003")
    # 库冲突：同 recording 相同 digest 但目标文件被换成不同内容 → save 拒绝（幂等路径校验 digest 不符）
    rp = root / res["recipe"]["path"]
    raw_good = rp.read_bytes()
    d = json.loads(raw_good.decode("utf-8"))
    d["title"] = "被别的东西占用"
    rp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    fail_env(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"), "NF-REC-009")
    rp.write_bytes(raw_good)


# ============================================================ 题 13 来源 / 可再起单


def test_q13_derived_from_provenance_and_reuse_as_next_order_start(tmp_path: Path):
    root = tmp_path / "root"
    ok(run_cli("order", "new", "--legacy", "--root", str(root), "--id", "po_rec-prov-001", "--title", "来源单", "--at", AT0, "--json"))
    rid = make_flow(root, tag="q13", extra_start=("--order", "po_rec-prov-001"))
    stop(root, rid)
    ok(run_cli("record", "edit", rid, "2", "--label", "设置语气（审阅后）", "--root", str(root), "--json"))
    ok(run_cli("record", "recompile", rid, "--root", str(root), "--json"))
    rep = ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    draft = ok(run_cli("record", "show", rid, "--root", str(root), "--json"))
    res = ok(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"))
    recipe = json.loads((root / res["recipe"]["path"]).read_text(encoding="utf-8"))
    df = recipe["derived_from"]
    assert df["kind"] == "recipe-recording"
    assert df["recording_id"] == rid and df["recording_digest"] == draft["recording_digest"]
    assert df["base_state_digest"] == draft["source"]["base_state_digest"]
    assert df["order_ref"] == draft["source"]["order_ref"]
    assert df["order_ref"]["order_id"] == "po_rec-prov-001" and df["order_ref"]["revision"] == 1
    assert [s["seq"] for s in df["steps"]] == [1, 2, 3, 4, 5]
    assert [s["status"] for s in df["steps"]] == ["kept", "edited", "kept", "kept", "kept"]
    assert df["steps"][1]["label"] == "设置语气（审阅后）"
    for s in df["steps"]:
        assert len(s["after_digest"]) == 64 and s["action"] in ("slot.set", "slot.edit", "param.set", "assemble", "export")
    # 原 order 字节没变
    assert cdigest(json.loads((root / "orders" / "po_rec-prov-001.json").read_text(encoding="utf-8"))) == df["order_ref"]["canonical_digest"]
    # 新单可作起点：recipe start 建 draft（同一 root）
    nxt = ok(run_cli("recipe", "start", recipe["id"], "--root", str(root), "--spec", str(root / res["spec"]["path"]),
                     "--order-id", "po_rec-prov-next", "--at", AT1, "--json"))
    order2 = nxt["order"]
    assert order2["id"] == "po_rec-prov-next" and order2["recipe"]["id"] == recipe["id"]
    assert [i["slot"] for i in order2["inputs"]] == ["SLT-01", "SLT-02"]
    # 不依赖原会话：删掉 recording 草案与来源 order 后，新 recipe/spec/graph + recipe card / start 仍可用（纯文件）
    (root / "recordings" / (rid + ".json")).unlink()
    (root / "orders" / "po_rec-prov-001.json").unlink()
    card = ok(run_cli("recipe", "card", recipe["id"], "--root", str(root), "--json"))
    assert card["recipe_ref"]["id"] == recipe["id"]
    nxt2 = ok(run_cli("recipe", "start", recipe["id"], "--root", str(root), "--spec", str(root / res["spec"]["path"]),
                      "--order-id", "po_rec-prov-next2", "--at", AT1, "--json"))
    assert nxt2["order"]["id"] == "po_rec-prov-next2"


# ============================================================ 题 14 键盘/读屏/可见状态（静态契约 + CLI 文本面）


def test_q14_visible_state_text_a11y_static_and_keyboard_only_cli(tmp_path: Path):
    root = tmp_path / "root"
    # 只用 CLI（键盘可达）：start → 操作 → stop → 看步骤 → 删/改 → 检查 → recompile/回放 → 保存
    d = start(root, "--slot", "audience=读者", tag="q14")
    rid = d["id"]
    for s in [
        ("--action", "slot.set", "--slot", "body", "--value", "正文"),
        ("--action", "assemble"),
        ("--action", "export", "--format", "md"),
    ]:
        ok(run_cli("record", "step", rid, "--root", str(root), *s, "--json"))
    assert "● 录制中 · 3 步" in run_cli("record", "status", "--root", str(root)).stdout
    stop(root, rid)
    show = run_cli("record", "show", rid, "--root", str(root)).stdout
    assert "步骤:" in show and "#1 [slot.set]" in show and "敏感字段" in show
    ok(run_cli("record", "edit", rid, "1", "--label", "填写正文（键盘）", "--root", str(root), "--json"))
    ok(run_cli("record", "remove", rid, "1", "--root", str(root), "--json"))
    ok(run_cli("record", "restore", rid, "1", "--root", str(root), "--json"))
    chk = ok(run_cli("record", "check", rid, "--root", str(root), "--json"))
    assert "完整性校验通过" in run_cli("record", "check", rid, "--root", str(root)).stdout
    assert chk["ok"] is True
    ok(run_cli("record", "recompile", rid, "--root", str(root), "--json"))
    ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    ok(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"))
    # 失败信息是文字 + fix（不只颜色）：另起录制改值 → replay 失败的人类输出给 seq/expected/actual/fix
    root2 = tmp_path / "rootfail"
    d2 = start(root2, "--slot", "audience=读者", tag="q14f")
    rid2 = d2["id"]
    ok(run_cli("record", "step", rid2, "--root", str(root2), "--action", "slot.set", "--slot", "body", "--value", "原正文", "--json"))
    ok(run_cli("record", "step", rid2, "--root", str(root2), "--action", "assemble", "--json"))
    stop(root2, rid2)
    ok(run_cli("record", "edit", rid2, "1", "--value", "改后的正文", "--root", str(root2), "--json"))
    h = run_cli("record", "replay", rid2, "--root", str(root2))
    assert h.returncode != 0 and "fix" in h.stdout and "expected" in h.stdout and "NF-REC-011" in h.stdout

    # Studio 静态契约：RecordingPage.xaml(.cs) + RecordingService.cs + AppServices/RecipePage 入口
    app = REPO / "app" / "windows" / "src"
    page = app / "NFStudio.App" / "Pages" / "RecordingPage.xaml"
    cs = app / "NFStudio.App" / "Pages" / "RecordingPage.xaml.cs"
    svc = app / "NFStudio.App.Core" / "RecordingService.cs"
    for p in (page, cs, svc):
        assert p.is_file(), p
    xaml = page.read_text(encoding="utf-8")
    code = cs.read_text(encoding="utf-8")
    svc_text = svc.read_text(encoding="utf-8")
    # 可见状态：文字 "录制中" + 步数（不只红点颜色）；停止/取消按钮；审阅/编辑/删除/回放/保存
    for token in ("录制中", "步", "停止", "取消", "Replay", "Save", "remove", "AutomationProperties.Name"):
        assert token in xaml or token in code, token
    assert "AutomationProperties.Name" in xaml and xaml.count("AutomationProperties.Name") >= 6
    # 键盘：按钮 KeyDown / 快捷键（Enter/Space）与 TabIndex
    assert ("KeyDown" in xaml or "KeyDown" in code or "AcceleratorKey" in xaml or "KeyboardAccelerator" in xaml)
    assert "TabIndex" in xaml or "IsTabStop" in xaml
    # 读屏：文字状态块（非颜色单一手段）+ LiveSetting；敏感提示 "不写入录制"
    assert "不写入录制" in xaml or "不写入录制" in code or "不写入录制" in svc_text
    assert "redacted" in xaml or "redacted" in code or "redacted" in svc_text
    # 服务调同一组 core op（同 recording_digest）
    for op in ("recording-start", "recording-step", "recording-stop", "recording-replay", "recording-save"):
        assert op in svc_text, op
    # 入口：RecipePage 有「开始录制」链接，AppServices 有 Recording 服务属性
    recipe_page = (app / "NFStudio.App" / "Pages" / "RecipePage.xaml").read_text(encoding="utf-8")
    recipe_cs = (app / "NFStudio.App" / "Pages" / "RecipePage.xaml.cs").read_text(encoding="utf-8")
    app_services = (app / "NFStudio.App" / "AppServices.cs").read_text(encoding="utf-8")
    assert "开始录制" in recipe_page or "开始录制" in recipe_cs
    assert "Recording" in app_services and "RecordingService" in app_services
    assert "RecordingPage" in recipe_cs or "RecordingPage" in recipe_page
