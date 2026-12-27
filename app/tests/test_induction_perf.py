"""V6-12 S5 性能量测（真 core subprocess；打印毫秒数，宽松正确性阈值，不冒充达标）。

内部工程预算（方案 §3.2）：10 份 × 1,000 块候选生成 p95 ≤ 500 ms；候选重排/编辑 ≤ 20 ms；
apply 保存 ≤ 300 ms；空输入 shape check ≤ 100 ms。这里量 core 子进程 wall（含进程启动）与
小 fixture CLI wall，供 §10 如实登记；不把未达标写成达标。
"""
from __future__ import annotations

import hashlib
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

import perf_gate

from conftest import REPO, run_cli

sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app import core as ncore  # noqa: E402
from nf_app.canonical import digest as dg  # noqa: E402


def _core_wall(core: Path, op: str, req: dict, loops: int = 3):
    payload = json.dumps(req, ensure_ascii=False).encode("utf-8")
    ts = []
    last = None
    for _ in range(loops):
        t0 = time.perf_counter()
        p = subprocess.run([str(core), op, "--in", "-"], input=payload, capture_output=True, timeout=300)
        ts.append((time.perf_counter() - t0) * 1000)
        last = json.loads(p.stdout.decode("utf-8"))
        assert p.returncode == 0, p.stderr.decode("utf-8", "replace")[:500]
    return ts, last


def _gen(samples: int, sections: int):
    """每个样例 1,000 个顶层块：sections 个 Header + (1000-sections) 个 Para（section id 两位 → sections<=99）。"""
    paras_total = 1000 - sections
    base, extra = divmod(paras_total, sections)
    out = []
    for j in range(samples):
        parts = []
        n = 0
        for i in range(1, sections + 1):
            parts.append("## 节%02d" % i)
            for _ in range(base + (1 if i <= extra else 0)):
                n += 1
                parts.append("第%02d份样例第%04d段正文内容，讲交付节奏与复盘。" % (j + 1, n))
        out.append("\n\n".join(parts) + "\n")
    return out


def _smp(name: str, text: str):
    return {"name": name, "format": "markdown", "text": text,
            "source_digest": hashlib.sha256(text.encode("utf-8")).hexdigest()}


def test_induction_perf_10x1000_and_small_fixture(tmp_path: Path, core: Path):
    # ---- 10 份 × 1,000 顶层块（500 Header + 500 Para）
    texts = _gen(10, 99)
    samples = [_smp("sample-%02d.md" % (j + 1), t) for j, t in enumerate(texts)]
    perf_results = []
    perf_state: dict = {}

    def _start_round() -> list[float]:
        ts, env = _core_wall(core, "induction-start", {"samples": samples}, loops=3)
        assert env["exit"] == 0, env.get("error")
        d = env["result"]
        assert len(d["samples"]) == 10 and all(s["block_count"] == 1000 for s in d["samples"])
        assert len([c for c in d["candidates"] if c["kind"] == "structure"]) == 1000
        assert len([c for c in d["candidates"] if c["kind"] == "slot"]) == 901
        perf_state["start"] = d
        return ts

    perf_results += perf_gate.measure(_start_round, [
        {"id": "induction.start_10x1000_blocks.p50", "budget_ms": 10000.0, "metric": "p50"},
    ], unit="ms")
    d = perf_state["start"]
    draft_mb = len(json.dumps(d, ensure_ascii=False).encode("utf-8")) / 1048576.0
    print("[perf] induction-start 10×1000 blocks: p50=%.1f ms (candidates=%d; draft=%.2f MB)"
          % (perf_results[-1].measured_ms, len(d["candidates"]), draft_mb))

    # ---- 候选编辑（单条 decide）与整份 check（全部 structure/slot 接受；constraints 留 proposed）
    def _decide_round() -> list[float]:
        ts, env = _core_wall(core, "induction-decide",
                             {"draft": d, "cid": "c-struct-01", "action": "accept"}, loops=5)
        assert env["exit"] == 0, env.get("error")
        return ts

    perf_results += perf_gate.measure(_decide_round, [
        {"id": "induction.decide_1_candidate.p50", "budget_ms": 3000.0, "metric": "p50"},
    ], unit="ms")
    print("[perf] induction-decide 1 条（draft=%d 候选）: p50=%.1f ms"
          % (len(d["candidates"]), perf_results[-1].measured_ms))

    big = json.loads(json.dumps(d))
    for c in big["candidates"]:
        if c["kind"] in ("structure", "slot"):
            c["status"] = "accepted"
    big["induction_digest"] = dg({k: v for k, v in big.items() if k not in ("induction_digest", "state")})

    def _check_round() -> list[float]:
        ts, env = _core_wall(core, "induction-check", {"draft": big}, loops=3)
        assert env["exit"] == 0, env.get("error")
        rep = env["result"]["report"]
        assert rep["verdict"] == "verified" and rep["ok"] is True and rep["shape_check"]["same_shape"] is True
        updated = env["result"]["draft"]
        assert len(updated["shape_check"]["skeleton_ast"]) == 1000
        return ts

    perf_results += perf_gate.measure(_check_round, [
        {"id": "induction.check_10x1000_blocks.p50", "budget_ms": 30000.0, "metric": "p50"},
    ], unit="ms")
    print("[perf] induction-check 10×1000 blocks（validate+spec/template/recipe+render+shape）: p50=%.1f ms"
          % perf_results[-1].measured_ms)

    # ---- 小 fixture 的 CLI check/apply wall（含 Python 启动 + core 子进程）
    base = tmp_path / "small"
    base.mkdir()
    a_text = "# 周报\n\n## 概述\n核心术语：北极星指标（NSM）已上线。\n\n## 风险\n- 风险一\n- 风险二\n"
    b_text = "# 周报\n\n## 概述\n核心术语：北极星指标（NSM）待复盘。\n\n## 风险\n- 风险三\n- 风险四\n"

    def ok(args):
        env = run_cli(*args, "--json").envelope()
        assert env["ok"], env
        return env["result"]

    small_state: dict = {"n": 0}

    def _small_root() -> tuple[Path, str]:
        idx = small_state["n"]
        small_state["n"] += 1
        sb = base / ("r%d" % idx)
        sb.mkdir()
        pa, pb = sb / "a.md", sb / "b.md"
        pa.write_bytes(a_text.encode("utf-8"))
        pb.write_bytes(b_text.encode("utf-8"))
        root = sb / "root"
        d0 = ok(["recipe", "induce", "start", str(pa), str(pb), "--root", str(root)])
        rid = d0["id"]
        cids = [c["cid"] for c in d0["candidates"] if c["kind"] in ("structure", "slot")]
        ok(["recipe", "induce", "accept", rid, *cids, "--root", str(root)])
        return root, rid

    def _cli_check_round() -> list[float]:
        root, rid = _small_root()
        t0 = time.perf_counter()
        rep2 = ok(["recipe", "induce", "check", rid, "--root", str(root)])
        elapsed = (time.perf_counter() - t0) * 1000
        assert rep2["verdict"] == "verified"
        small_state["check_root"] = root
        small_state["check_rid"] = rid
        return [elapsed]

    perf_results += perf_gate.measure(_cli_check_round, [
        {"id": "induction.small_fixture_cli_check.sum", "budget_ms": 15000.0, "metric": "sum"},
    ], unit="ms")

    def _cli_apply_round() -> list[float]:
        root, rid = _small_root()
        t0 = time.perf_counter()
        res = ok(["recipe", "induce", "apply", rid, "--confirm", "--root", str(root)])
        elapsed = (time.perf_counter() - t0) * 1000
        assert res["applied"] is True and res["already_applied"] is False
        small_state["apply_root"] = root
        small_state["apply_rid"] = rid
        return [elapsed]

    perf_results += perf_gate.measure(_cli_apply_round, [
        {"id": "induction.small_fixture_cli_apply.sum", "budget_ms": 15000.0, "metric": "sum"},
    ], unit="ms")
    print("[perf] small fixture CLI check=%.1f ms; CLI apply(write recipe/spec/graph/template tree)=%.1f ms"
          % (perf_results[-2].measured_ms, perf_results[-1].measured_ms))

    # 小 fixture 的 core-only check wall（空输入 shape check 预算 ≤100ms 的对照；含 core 进程启动）
    root = small_state["apply_root"]
    rid = small_state["apply_rid"]
    small_draft = json.loads((root / "inductions" / (rid + ".json")).read_text(encoding="utf-8"))
    cs_ts, cs_env = _core_wall(core, "induction-check", {"draft": small_draft}, loops=5)
    assert cs_env["exit"] == 0 and cs_env["result"]["report"]["ok"] is True
    print("[perf] small fixture core-only induction-check: p50=%.1f ms max=%.1f ms"
          % (statistics.median(cs_ts), max(cs_ts)))

    # 宽松正确性/防回归阈值通过 perf_gate 归因（预算原值不变：start 10s / decide 3s / check 30s / CLI check,apply 15s）
    perf_gate.enforce(perf_results)
