"""V6-13 S5 性能量测：core 子进程 wall（含进程启动）+ CLI wall + 录制关闭零开销。

in-process 预算量测（step p95 ≤20ms / check ≤30ms / replay ≤2s / save ≤300ms）在
app/core/tests/recording_perf.rs（cargo test --release --test recording_perf -- --nocapture）；
这里量含进程启动的 wall，如实登记，不把未达标写成达标。
"""
from __future__ import annotations

import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

from conftest import REPO, run_cli

sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app import core as ncore  # noqa: E402
import perf_gate

AT0 = "2026-12-16T00:00:00Z"


def _core_wall(core: Path, op: str, req: dict, loops: int = 5):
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


def _ok(res):
    env = res.envelope()
    assert env["ok"], env
    return env["result"]


def test_recording_perf_subprocess_wall_and_zero_overhead(tmp_path: Path, core: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    # 录制关闭时零记录开销：没显式 start 时 list/常规读取不创建 recordings/ 任何文件
    assert _ok(run_cli("record", "list", "--root", str(root), "--json"))["count"] == 0
    assert not (root / "recordings").exists()
    assert not (root / "recordings" / "active.json").exists()

    d = _ok(run_cli("record", "start", "--root", str(root), "--title", "perf 10 步", "--at", AT0, "--nonce", "perf",
                   "--slot", "audience=开发团队", "--param", "tone=neutral", "--json"))
    rid = d["id"]
    assert (root / "recordings" / (rid + ".json")).is_file()
    # 10 步小 fixture：slot.set/param.set 混合 + assemble + export(md+json)
    for i in range(6):
        a = "slot.set" if i % 2 == 0 else "param.set"
        args = ["--slot", "s%02d" % i, "--value", "正文 %02d：用于装配与回放对账。" % i] if a == "slot.set" else ["--param", "p%02d" % i, "--value", str(i)]
        _ok(run_cli("record", "step", rid, "--root", str(root), "--action", a, *args, "--json"))
    _ok(run_cli("record", "step", rid, "--root", str(root), "--action", "assemble", "--json"))
    _ok(run_cli("record", "step", rid, "--root", str(root), "--action", "export", "--format", "md", "--json"))
    _ok(run_cli("record", "step", rid, "--root", str(root), "--action", "export", "--format", "json", "--json"))
    _ok(run_cli("record", "step", rid, "--root", str(root), "--action", "slot.set", "--slot", "tail", "--value", "末段", "--json"))
    _ok(run_cli("record", "stop", rid, "--root", str(root), "--at", "2026-12-16T00:00:10Z", "--json"))
    n_steps = len(json.loads((root / "recordings" / (rid + ".json")).read_text(encoding="utf-8"))["steps"])
    assert n_steps == 10

    chk_ts, chk_env = _core_wall(core, "recording-check", {"root": str(root), "recording_id": rid}, loops=5)
    assert chk_env["exit"] == 0 and chk_env["result"]["ok"] is True
    rep_ts, rep_env = _core_wall(core, "recording-replay", {"root": str(root), "recording_id": rid}, loops=5)
    assert rep_env["exit"] == 0 and rep_env["result"]["report"]["ok"] is True

    t0 = time.perf_counter()
    rep_cli = _ok(run_cli("record", "replay", rid, "--root", str(root), "--json"))
    t_replay_cli = (time.perf_counter() - t0) * 1000
    assert rep_cli["ok"] is True
    t0 = time.perf_counter()
    saved = _ok(run_cli("record", "save", rid, "--root", str(root), "--confirm", "--json"))
    t_save_cli = (time.perf_counter() - t0) * 1000
    assert saved["applied"] is True

    print("\n[perf] recording-check core-wall(5x) p50=%.1f ms max=%.1f ms" % (statistics.median(chk_ts), max(chk_ts)))
    print("[perf] recording-replay core-wall(5x) p50=%.1f ms max=%.1f ms (10 steps)" % (statistics.median(rep_ts), max(rep_ts)))
    print("[perf] CLI replay wall=%.1f ms; CLI save wall=%.1f ms (10 steps)" % (t_replay_cli, t_save_cli))
    print("[perf] 录制关闭零开销：未 start 时 root 无 recordings/ 文件（显式 start 才建录音目录）")
    # 宽松防回归阈值（含进程启动的 wall；预算达标状态见方案 §10 实测）
    perf_results.append(perf_gate.check_samples("recording_perf.recording_check_core.p50", budget_ms=5000.0, metric="p50", samples_ms=chk_ts, environment=_perf_env))
    perf_results.append(perf_gate.check_samples("recording_perf.recording_replay_core.p50", budget_ms=5000.0, metric="p50", samples_ms=rep_ts, environment=_perf_env))
    perf_results.append(perf_gate.check_samples("recording_perf.t_replay_cli.max", budget_ms=10000.0, metric="max", samples_ms=[(t_replay_cli)], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("recording_perf.t_save_cli.max", budget_ms=10000.0, metric="max", samples_ms=[(t_save_cli)], environment=_perf_env))
    perf_gate.enforce(perf_results)
