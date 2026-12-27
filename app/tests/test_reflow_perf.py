"""V6-11 S5 性能量测（真 core subprocess；打印毫秒数，宽松正确性阈值，不冒充达标）。

预算（方案 §3.2，内部工程预算）：1k blocks 向导打开 p95 ≤100ms；选区/角色标注每次交互 ≤20ms；
纯模型校验 ≤50ms；样例回放（小 fixture）≤2s；apply 写新文件 ≤300ms。这里量 core 子进程 wall
（含进程启动），供 §10 如实登记；CLI/MCP 子进程另加 Python/HTTP 开销。
"""
from __future__ import annotations

import hashlib
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

from conftest import REPO, run_cli

sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app import core as ncore  # noqa: E402
from nf_app.canonical import digest as dg  # noqa: E402
import reflow_fixture as rf  # noqa: E402
import perf_gate


def _build_1k(tmp_path: Path):
    src = rf.make_source(tmp_path, tag="perf", order_id="po_perf-0001")
    root, rd = src["root"], src["run_dir"]
    order = json.loads((root / "orders" / (src["order_id"] + ".json")).read_text(encoding="utf-8"))
    run = json.loads((rd / "run.json").read_text(encoding="utf-8"))
    prov = json.loads((rd / "provenance.json").read_text(encoding="utf-8"))
    n = 1000
    text = "\n\n".join("段落%04d：这是第%04d段的正文内容。" % (i, i) for i in range(n)) + "\n"
    raw = hashlib.sha256(text.encode("utf-8")).hexdigest()
    prov["artifact_digest"] = raw
    prov.pop("provenance_digest", None)
    prov["provenance_digest"] = dg(prov)
    (rd / "result.md").write_bytes(text.encode("utf-8"))
    (rd / "provenance.json").write_text(json.dumps(prov, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    t0 = time.perf_counter()
    sdir = ncore.call_ok("sdir-import", {"markdown": text, "created_at": order["updated_at"],
                                         "source": {"name": "result.md", "mime": "text/markdown"}})
    t_import = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    env = ncore.call("reflow-start", {"order": order, "run": run, "provenance": prov, "artifact_text": text,
                                      "document": sdir, "pack_ref": src["recipe"]["refs"]["pack"]})
    t_start = (time.perf_counter() - t0) * 1000
    assert env["exit"] == 0, env.get("error")
    draft = env["result"]
    assert len(draft["source"]["blocks"]) == n and sum(1 for b in draft["source"]["blocks"] if b["anchor"]) == n
    return {"src": src, "root": root, "order": order, "run": run, "prov": prov, "text": text,
            "sdir": sdir, "draft": draft, "t_import": t_import, "t_start": t_start}


def _core_wall(core: Path, op: str, req: dict, loops: int = 5):
    payload = json.dumps(req, ensure_ascii=False).encode("utf-8")
    ts = []
    last = None
    for _ in range(loops):
        t0 = time.perf_counter()
        p = subprocess.run([str(core), op, "--in", "-"], input=payload, capture_output=True, timeout=120)
        ts.append((time.perf_counter() - t0) * 1000)
        last = json.loads(p.stdout.decode("utf-8"))
    return ts, last


def test_reflow_perf_1k_and_small_fixture(tmp_path: Path, core: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    b = _build_1k(tmp_path)
    draft, blocks = b["draft"], b["draft"]["source"]["blocks"]
    print("\n[perf] sdir-import 1k blocks = %.1f ms; reflow-start(1k) = %.1f ms" % (b["t_import"], b["t_start"]))
    sel_ts, sel_env = _core_wall(core, "reflow-select",
                                 {"blocks": blocks, "selector": {"kind": "block", "block_id": blocks[-1]["block_id"]}}, 10)
    assert sel_env["exit"] == 0 and sel_env["result"]["text"] == blocks[-1]["text"]
    p50_sel = statistics.median(sel_ts)
    print("[perf] 1k block select p50 = %.1f ms (max %.1f)" % (p50_sel, max(sel_ts)))
    dec = {"role": "slot", "selector": {"kind": "block", "block_id": blocks[-1]["block_id"]},
           "slot": {"name": "槽位 1000", "kind": "text", "required": True, "example": blocks[-1]["text"]}}
    dec_ts, dec_env = _core_wall(core, "reflow-decide", {"reflow": draft, "decision": dec}, 5)
    assert dec_env["exit"] == 0, dec_env.get("error")
    print("[perf] 1k block decide p50 = %.1f ms" % statistics.median(dec_ts))
    # 全 1000 块决定（slot）→ check 覆盖/模板/回放 1000 占位符
    decisions = []
    for i, blk in enumerate(blocks):
        decisions.append({"id": ("map-%02d" % (i + 1)) if i + 1 < 100 else ("map-%d" % (i + 1)),
                          "selector": {"kind": "block", "block_id": blk["block_id"], "block_hash": blk["block_hash"]},
                          "role": "slot",
                          "slot": {"slot_id": "SLT-%04d" % (i + 1), "name": "槽位%04d" % (i + 1), "kind": "text",
                                   "required": True, "example": blk["text"], "constraints": []}})
    seed = dg({"schema": "nf-recipe-reflow-plan/1", "source": draft["source"], "decisions": decisions})
    s12 = seed[:12]
    target = {"recipe": {"id": "rcp-rfl-" + s12, "version": "0.1.0"}, "template": {"id": "tpl-rfl-" + s12, "version": "0.1.0"},
              "spec": {"id": "rfl-spec-" + s12, "version": "0.1.0"}, "graph": {"id": "rfl-graph-" + s12, "version": "0.1.0"},
              "asset_refs": [], "rule_refs": []}
    inputs = {"SLT-%04d" % (i + 1): blk["text"] for i, blk in enumerate(blocks)}
    big = dict(draft)
    big["decisions"] = decisions
    big["target"] = target
    big["replay"] = {"compare_rule": "exact_bytes", "expected_digest": draft["replay"]["expected_digest"],
                     "actual_digest": None, "matched": False, "inputs": inputs, "replay_ref": None}
    big["reflow_digest"] = dg({k: v for k, v in big.items() if k not in ("reflow_digest", "state")})
    req = {"reflow": big, "order": b["order"], "run": b["run"], "provenance": b["prov"],
           "artifact_text": b["text"], "document": b["sdir"]}
    t0 = time.perf_counter()
    env = ncore.call("reflow-check", req)
    t_chk1k = (time.perf_counter() - t0) * 1000
    assert env["exit"] == 0, env.get("error")
    rep = env["result"]["report"]
    assert rep["verdict"] == "verified" and rep["ok"] is True and rep["replay"]["matched"] is True
    assert rep["coverage"]["covered"] == 1000 and rep["derived"]["slot_count"] == 1000
    print("[perf] 1k blocks reflow-check (validate+spec+template+replay) = %.1f ms" % t_chk1k)
    # 小 fixture：CLI start→check→apply 的 core 段 / CLI wall（CLI wall 含 Python 启动）
    src = rf.make_source(tmp_path, tag="small", order_id="po_perf-small")
    root = src["root"]
    env = run_cli("recipe", "reflow", "start", src["order_id"], "--root", str(root), "--json").envelope()
    assert env["ok"], env
    rid = env["result"]["id"]
    bx = {blk["text"]: blk["block_id"] for blk in env["result"]["source"]["blocks"]}
    for args in (("--block", bx["开场"], "--role", "fixed"), ("--block", bx["法师"], "--role", "slot", "--name", "角色"),
                 ("--block", bx["塔"], "--role", "slot", "--name", "地点"), ("--block", bx["正文"], "--role", "fixed"),
                 ("--block", bx["正文内容。"], "--role", "slot", "--name", "正文"),
                 ("--block", bx["正文不得为空。"], "--role", "rule", "--landing", "slot_constraint", "--applies-to", "SLT-03", "--constraint-op", "non_empty"),
                 ("--block", bx["品牌口号：以证据说话。"], "--role", "asset", "--asset-kind", "quote", "--asset-name", "品牌口号")):
        e = run_cli("recipe", "reflow", "decide", rid, "--root", str(root), *args, "--json").envelope()
        assert e["ok"], e
    t0 = time.perf_counter()
    e = run_cli("recipe", "reflow", "check", rid, "--root", str(root), "--json").envelope()
    t_cli_check = (time.perf_counter() - t0) * 1000
    assert e["ok"], e
    rep2 = e["result"]
    t0 = time.perf_counter()
    e2 = run_cli("recipe", "reflow", "apply", rid, "--root", str(root), "--confirm", "--json").envelope()
    t_cli_apply = (time.perf_counter() - t0) * 1000
    assert e2["ok"], e2
    print("[perf] small fixture CLI check = %.1f ms; CLI apply(write 8+ files) = %.1f ms" % (t_cli_check, t_cli_apply))
    # 宽松正确性/防回归阈值（不作预算达标声明；预算对照如实写 §10）
    perf_results.append(perf_gate.check_samples("reflow_perf.select_1k.p50", budget_ms=500.0, metric="p50", samples_ms=sel_ts, environment=_perf_env))
    perf_results.append(perf_gate.check_samples("reflow_perf.decide_1k.p50", budget_ms=2000.0, metric="p50", samples_ms=dec_ts, environment=_perf_env))
    perf_results.append(perf_gate.check_samples("reflow_perf.t_chk1k.max", budget_ms=30000.0, metric="max", samples_ms=[(t_chk1k)], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("reflow_perf.t_cli_check.max", budget_ms=10000.0, metric="max", samples_ms=[(t_cli_check)], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("reflow_perf.t_cli_apply.max", budget_ms=10000.0, metric="max", samples_ms=[(t_cli_apply)], environment=_perf_env))
    perf_gate.enforce(perf_results)
