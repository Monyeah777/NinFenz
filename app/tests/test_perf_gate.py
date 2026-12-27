"""Unit tests for the isolation-aware perf gate (app/tests/perf_gate.py).

These tests use synthetic measurements and injected environment snapshots; they do
not depend on the host being quiet and do not run the legacy E2E perf workloads.
"""
from __future__ import annotations

import json

import pytest

import perf_gate as pg


def _quiet(round_no: int = 1) -> dict:
    return {
        "round": round_no,
        "cpu_busy_pct": 3.0,
        "cpu_freq": {"current_mhz": 2600.0, "max_mhz": 2600.0, "ratio": 1.0},
        "python_cpu_calibration_ms": 33.0,
        "core_spawn_calibration_ms": 9.0,
        "calibration_ratio": 1.02,
        "noisy": False,
        "noise_reasons": [],
    }


def _busy(round_no: int = 1, ratio: float = 1.8, busy: float = 85.0) -> dict:
    return {
        "round": round_no,
        "cpu_busy_pct": busy,
        "cpu_freq": {"current_mhz": 1800.0, "max_mhz": 2600.0, "ratio": 0.69},
        "python_cpu_calibration_ms": 60.0,
        "core_spawn_calibration_ms": 16.0,
        "calibration_ratio": ratio,
        "noisy": True,
        "noise_reasons": [f"cpu_busy_pct={busy}>30.0", f"python_cpu_calibration_ratio={ratio:.2f}>1.35"],
    }


def _baseline(entries: dict | None = None, thresholds: dict | None = None) -> dict:
    checks = entries or {
        "unit.op.p95": {"metric": "p95", "budget_ms": 100.0, "baseline_ms": 60.0, "relative_limit": 1.25},
        "unit.op.max": {"metric": "max", "budget_ms": 1000.0, "baseline_ms": 100.0, "relative_limit": 1.25},
    }
    return {"schema": "nf-perf-gate-baseline/1", "checks": checks, "thresholds": thresholds or {}}


def _measure(round_fn, specs, *, env_provider=None, baseline=None, max_rounds=None, unit="ms"):
    return pg.measure(
        round_fn,
        specs,
        unit=unit,
        max_rounds=max_rounds,
        baseline=baseline if baseline is not None else _baseline(),
        env_provider=env_provider or (lambda r: _quiet(r)),
        persist=False,
    )


def test_quiet_under_budget_is_ok_and_carries_environment() -> None:
    res = _measure(lambda: [50.0, 55.0, 58.0, 60.0], [{"id": "unit.op.p95", "budget_ms": 100.0, "metric": "p95"}])[0]
    assert res.verdict == "ok" and res.rounds == 1
    payload = res.to_dict()
    assert payload["measured_ms"] == 60.0 and payload["budget_ms"] == 100.0
    assert payload["baseline_ms"] == 60.0 and payload["ratio"] == 1.0
    env = payload["environments"][0]
    assert env["cpu_busy_pct"] == 3.0 and env["cpu_freq"]["current_mhz"] == 2600.0
    assert env["python_cpu_calibration_ms"] == 33.0 and env["noisy"] is False
    assert payload["verdict"] == "ok" and "environment" not in payload


def test_quiet_over_budget_is_a_real_failure_named_over_budget() -> None:
    # baseline 85ms is close to the 80ms budget: 92ms is over budget but only 1.08x baseline,
    # i.e. NOT a baseline-relative regression -> attributed over_budget, still red.
    base = _baseline({"unit.op.p95": {"metric": "p95", "budget_ms": 80.0, "baseline_ms": 85.0, "relative_limit": 1.25}})
    res = _measure(lambda: [90.0, 91.0, 92.0], [{"id": "unit.op.p95", "budget_ms": 80.0, "metric": "p95"}],
                   baseline=base)[0]
    assert res.verdict == "over_budget" and res.rounds == 3
    assert res.measured_ms > res.budget_ms and res.ratio <= res.relative_limit
    with pytest.raises(AssertionError) as exc:
        pg.enforce([res])
    text = str(exc.value)
    assert "PERF GATE FAIL" in text and "over_budget" in text
    assert "measured=" in text and "budget=80.00ms" in text and "baseline=85.00ms" in text and "ratio=" in text
    assert "cpu_busy_pct=3.0" in text


def test_under_absolute_budget_is_green_even_if_baseline_ratio_is_high() -> None:
    # The legal SLO is the absolute budget. A slow (but in-budget) reading is not a
    # failure; its high ratio is still recorded for attribution.
    base = _baseline({"unit.op.p95": {"metric": "p95", "budget_ms": 200.0, "baseline_ms": 60.0, "relative_limit": 1.25}})
    res = _measure(lambda: [90.0], [{"id": "unit.op.p95", "budget_ms": 200.0, "metric": "p95"}],
                   baseline=base, max_rounds=3)[0]
    assert res.measured_ms < res.budget_ms
    assert res.verdict == "ok" and res.ratio > res.relative_limit
    pg.enforce([res])


def test_busy_over_budget_is_inconclusive_skip_not_pass_and_not_fail() -> None:
    # measured 200ms, budget 100ms; baseline 100ms, rel 1.25; env slowdown 1.8 ->
    # allowance 1.25*1.8=2.25, ratio 2.0 is explained by the noisy host.
    base = _baseline({"unit.op.p95": {"metric": "p95", "budget_ms": 100.0, "baseline_ms": 100.0, "relative_limit": 1.25}})
    res = _measure(lambda: [200.0], [{"id": "unit.op.p95", "budget_ms": 100.0, "metric": "p95"}],
                   baseline=base, env_provider=lambda r: _busy(r, ratio=1.8, busy=85.0))[0]
    assert res.verdict == "noisy_environment" and res.env_noisy is True
    assert res.env_slowdown == 1.8 and res.env_noise_reasons
    assert res.measured_ms == 200.0 and res.budget_ms == 100.0 and res.ratio == 2.0
    with pytest.raises(pytest.skip.Exception) as exc:
        pg.enforce([res])
    msg = str(exc.value)
    assert "INCONCLUSIVE" in msg and "noisy_environment" in msg
    assert "measured=200.00ms" in msg and "budget=100.00ms" in msg and "ratio=2.000" in msg
    assert "cpu_busy_pct=85.0" in msg and "calibration_ratio=1.8" in msg


def test_busy_but_beyond_explained_slowdown_is_still_red() -> None:
    # Same noisy host (slowdown 1.5) but measured is 4x baseline: not explained -> regressed.
    base = _baseline({"unit.op.p95": {"metric": "p95", "budget_ms": 150.0, "baseline_ms": 100.0, "relative_limit": 1.25}})
    res = _measure(lambda: [400.0], [{"id": "unit.op.p95", "budget_ms": 150.0, "metric": "p95"}],
                   baseline=base, env_provider=lambda r: _busy(r, ratio=1.5))[0]
    assert res.verdict == "regressed"
    with pytest.raises(AssertionError):
        pg.enforce([res])


def test_measured_under_budget_on_busy_host_is_honestly_ok() -> None:
    # A real measurement below the absolute budget is a pass even on a loaded host.
    res = _measure(lambda: [80.0], [{"id": "unit.op.p95", "budget_ms": 100.0, "metric": "p95"}],
                   env_provider=lambda r: _busy(r))[0]
    assert res.verdict == "ok" and res.env_noisy is True
    pg.enforce([res])


def test_retry_median_absorbs_one_spike_and_records_every_round() -> None:
    rounds = iter([[1200.0], [800.0], [900.0]])
    calls = {"rounds": 0}
    def env(r):
        calls["rounds"] += 1
        return _quiet(r)
    res = _measure(lambda: next(rounds), [{"id": "unit.op.max", "budget_ms": 1000.0, "metric": "max"}],
                   baseline=_baseline({"unit.op.max": {"metric": "max", "budget_ms": 1000.0,
                                                       "baseline_ms": 800.0, "relative_limit": 1.25}}),
                   env_provider=env)[0]
    assert res.rounds == 3 and calls["rounds"] == 3
    assert res.round_metrics_ms == [1200.0, 800.0, 900.0], "slow outlier must be kept in the record"
    assert res.measured_ms == 900.0, "median of rounds, never min-of-runs"
    assert res.verdict == "ok"


def test_first_round_within_budget_does_not_retry() -> None:
    calls = {"n": 0}
    def rnd():
        calls["n"] += 1
        return [40.0]
    res = _measure(rnd, [{"id": "unit.op.p95", "budget_ms": 100.0, "metric": "p95"}])[0]
    assert calls["n"] == 1 and res.rounds == 1 and res.verdict == "ok"


def test_retry_median_stays_red_for_sustained_regression() -> None:
    seq = iter([[500.0], [610.0], [560.0]])
    res = _measure(lambda: next(seq), [{"id": "unit.op.p95", "budget_ms": 100.0, "metric": "p95"}],
                   max_rounds=3)[0]
    assert res.rounds == 3 and res.measured_ms == 560.0 and res.verdict == "regressed"
    with pytest.raises(AssertionError):
        pg.enforce([res])


def test_budget_or_metric_mismatch_is_config_error_not_silent_relax() -> None:
    with pytest.raises(pg.PerfGateConfigError, match="budget mismatch"):
        _measure(lambda: [1.0], [{"id": "unit.op.p95", "budget_ms": 120.0, "metric": "p95"}])
    with pytest.raises(pg.PerfGateConfigError, match="metric mismatch"):
        _measure(lambda: [1.0], [{"id": "unit.op.max", "budget_ms": 1000.0, "metric": "p95"}])
    with pytest.raises(pg.PerfGateConfigError, match="no entry"):
        _measure(lambda: [1.0], [{"id": "unknown.check", "budget_ms": 10.0, "metric": "p95"}])


def test_missing_baseline_file_fails_closed(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(pg, "BASELINE_PATH", tmp_path / "missing.json")
    pg._BASELINE_CACHE.clear()
    with pytest.raises(pg.PerfGateConfigError, match="baseline missing"):
        pg.measure(lambda: [1.0], [{"id": "x", "budget_ms": 10.0, "metric": "p95"}], persist=False)


def test_metric_definitions_are_nearest_rank_and_median() -> None:
    assert pg._metric_value([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20], "p95") == 19.0
    assert pg._metric_value([31, 17, 5, 9, 3], "p50") == 9.0
    assert pg._metric_value([1, 2, 3], "max") == 3.0 and pg._metric_value([1, 2, 3], "min") == 1.0
    assert pg._metric_value([1, 2, 3], "mean") == 2.0 and pg._metric_value([1, 2, 3], "sum") == 6.0


def test_classify_is_pure_and_covers_all_four_outcomes() -> None:
    c = pg.classify
    assert c(measured_ms=80, budget_ms=100, baseline_ms=90)[0] == "ok"
    assert c(measured_ms=80, budget_ms=100, baseline_ms=40)[0] == "ok"  # budget compliance wins
    assert c(measured_ms=130, budget_ms=100, baseline_ms=60)[0] == "regressed"
    assert c(measured_ms=110, budget_ms=100, baseline_ms=95)[0] == "over_budget"
    assert c(measured_ms=110, budget_ms=100, baseline_ms=95, env_noisy=True, slowdown=1.5)[0] == "noisy_environment"
    assert c(measured_ms=340, budget_ms=100, baseline_ms=95, env_noisy=True, slowdown=1.5)[0] == "noisy_environment"
    assert c(measured_ms=500, budget_ms=100, baseline_ms=95, env_noisy=True, slowdown=1.5)[0] == "regressed"
    assert c(measured_ms=110, budget_ms=100, baseline_ms=None, env_noisy=True, slowdown=1.0)[0] == "noisy_environment"
    assert c(measured_ms=110, budget_ms=100, baseline_ms=None, env_noisy=False, slowdown=1.0)[0] == "over_budget"


def test_build_baseline_from_capture_uses_medians_and_calibration(tmp_path) -> None:
    cap = tmp_path / "capture.jsonl"
    def rec(cid, metric, budget, rounds, env):
        return json.dumps({"check_id": cid, "metric": metric, "budget_ms": budget,
                           "round_metrics_ms": rounds, "environments": env,
                           "recorded_at": "2026-12-27T00:00:00+00:00", "captured": True})
    lines = [
        rec("a.p95", "p95", 100.0, [50.0, 52.0, 54.0], [_quiet()]),
        rec("b.max", "max", 500.0, [200.0, 210.0, 260.0], [_quiet(), _quiet(2)]),
    ]
    cap.write_text("\n".join(lines) + "\n", encoding="utf-8")
    doc = pg.build_baseline_from_capture(cap, tmp_path / "BASELINE.json")
    assert doc["schema"] == "nf-perf-gate-baseline/1"
    assert doc["checks"]["a.p95"]["baseline_ms"] == 52.0
    assert doc["checks"]["a.p95"]["relative_limit"] == 1.25
    assert doc["checks"]["b.max"]["baseline_ms"] == 210.0
    assert doc["checks"]["b.max"]["relative_limit"] > 1.25
    assert doc["calibration"]["python_cpu_ms"] == 33.0
    assert doc["calibration"]["core_spawn_ms"] == 9.0
    saved = json.loads((tmp_path / "BASELINE.json").read_text(encoding="utf-8"))
    assert saved["checks"]["a.p95"]["budget_ms"] == 100.0


def test_build_baseline_refuses_noisy_capture_by_default(tmp_path) -> None:
    cap = tmp_path / "capture.jsonl"
    cap.write_text(json.dumps({"check_id": "a.p95", "metric": "p95", "budget_ms": 100.0,
                               "round_metrics_ms": [700.0, 800.0, 900.0],
                               "environments": [_busy()], "captured": True}) + "\n", encoding="utf-8")
    with pytest.raises(pg.PerfGateConfigError, match="noisy preflight"):
        pg.build_baseline_from_capture(cap, tmp_path / "BASELINE.json")
    doc = pg.build_baseline_from_capture(cap, tmp_path / "BASELINE.json", allow_noisy=True)
    assert doc["checks"]["a.p95"]["baseline_ms"] == 800.0


def test_snapshot_environment_has_required_fields() -> None:
    env = pg.snapshot_environment(None)
    for key in ("captured_at", "cpu_count", "cpu_busy_pct", "cpu_freq",
                "python_cpu_calibration_ms", "core_spawn_calibration_ms",
                "calibration_ratio", "noisy", "noise_reasons"):
        assert key in env, key
    assert isinstance(env["noisy"], bool) and isinstance(env["noise_reasons"], list)
    assert env["python_cpu_calibration_ms"] > 0

def test_build_baseline_from_references_keeps_budget_and_provisional(tmp_path) -> None:
    refs = {
        "checks": {
            "x.p95": {"metric": "p95", "budget_ms": 100.0, "baseline_ms": 50.0, "relative_limit": 1.3,
                      "source": "doc line 1", "provisional": True},
        },
        "calibration": {"python_cpu_ms": 33.9, "core_spawn_ms": 9.2},
        "thresholds": {"noisy_regression_guard": 2.0},
    }
    doc = pg.build_baseline_from_references(refs, tmp_path / "BASELINE.json")
    assert doc["schema"] == "nf-perf-gate-baseline/1"
    assert doc["checks"]["x.p95"]["baseline_ms"] == 50.0 and doc["checks"]["x.p95"]["provisional"] is True
    assert doc["thresholds"]["noisy_regression_guard"] == 2.0
    assert doc["calibration"]["python_cpu_ms"] == 33.9
    assert doc["capture"]["provisional"] == ["x.p95"]
    # the built doc feeds measure and still rejects a drifted test budget
    res = pg.measure(lambda: [40.0], [{"id": "x.p95", "budget_ms": 100.0, "metric": "p95"}],
                     baseline=doc, env_provider=lambda r: _quiet(r), persist=False)[0]
    assert res.verdict == "ok" and res.baseline_ms == 50.0
    with pytest.raises(pg.PerfGateConfigError, match="budget mismatch"):
        pg.measure(lambda: [40.0], [{"id": "x.p95", "budget_ms": 101.0, "metric": "p95"}],
                   baseline=doc, env_provider=lambda r: _quiet(r), persist=False)


def test_check_samples_judges_prerecorded_p95_in_one_round() -> None:
    base = _baseline()
    res = pg.check_samples("unit.op.p95", budget_ms=100.0, metric="p95",
                           samples_ms=[10.0, 20.0, 30.0, 90.0, 95.0],
                           environment=_quiet(), baseline=base, persist=False)
    assert res.verdict == "ok" and res.rounds == 1
    assert res.measured_ms == 95.0 and res.budget_ms == 100.0 and res.baseline_ms == 60.0
    assert res.environments[0]["cpu_busy_pct"] == 3.0
    assert res.captured is False
    # the pre-measurement snapshot is carried verbatim, not re-taken after the fact
    assert res.environments[0]["noise_reasons"] == []


def test_check_samples_keeps_absolute_budget_and_noise_attribution() -> None:
    base = _baseline({"unit.op.max": {"metric": "max", "budget_ms": 1000.0, "baseline_ms": 1000.0, "relative_limit": 1.25}})
    over = pg.check_samples("unit.op.max", budget_ms=1000.0, metric="max", samples_ms=[1050.0],
                            environment=_quiet(), baseline=base, persist=False)
    assert over.verdict == "over_budget" and over.rounds == 1
    with pytest.raises(AssertionError, match="PERF GATE FAIL"):
        pg.enforce([over])
    noisy = pg.check_samples("unit.op.max", budget_ms=1000.0, metric="max", samples_ms=[1500.0],
                             environment=_busy(ratio=1.8), baseline=base, persist=False)
    assert noisy.verdict == "noisy_environment" and noisy.env_noisy is True
    with pytest.raises(pytest.skip.Exception, match="PERF GATE INCONCLUSIVE"):
        pg.enforce([noisy])
    # unit='s' converts to ms before judging
    secs = pg.check_samples("unit.op.max", budget_ms=1000.0, metric="max", samples_ms=[0.95],
                            unit="s", environment=_quiet(), baseline=base, persist=False)
    assert secs.verdict == "ok" and secs.measured_ms == 950.0


def test_check_samples_is_fail_closed_without_environment_or_matching_budget() -> None:
    base = _baseline()
    with pytest.raises(pg.PerfGateConfigError, match="pre-measurement environment"):
        pg.check_samples("unit.op.max", budget_ms=1000.0, metric="max", samples_ms=[1.0],
                         environment=None, baseline=base, persist=False)  # type: ignore[arg-type]
    with pytest.raises(pg.PerfGateConfigError, match="budget mismatch"):
        pg.check_samples("unit.op.max", budget_ms=999.0, metric="max", samples_ms=[1.0],
                         environment=_quiet(), baseline=base, persist=False)
    with pytest.raises(pg.PerfGateConfigError, match="metric mismatch"):
        pg.check_samples("unit.op.max", budget_ms=1000.0, metric="p95", samples_ms=[1.0],
                         environment=_quiet(), baseline=base, persist=False)


def test_preflight_returns_snapshot_with_noisy_flag() -> None:
    env = pg.preflight()
    for key in ("cpu_busy_pct", "python_cpu_calibration_ms", "calibration_ratio", "noisy", "noise_reasons"):
        assert key in env, key
    assert isinstance(env["noisy"], bool) and isinstance(env["noise_reasons"], list)


def test_cpu_calibration_waits_out_boost_window_once_per_process(monkeypatch) -> None:
    monkeypatch.setattr(pg, "_CPU_CALIB_WARMUP_S", 0.05)
    monkeypatch.setattr(pg, "_CPU_WARM_UNTIL", None)
    slept = pg._wait_cpu_steady_state()
    assert slept >= 0.04
    deadline = pg._CPU_WARM_UNTIL
    sleeps = []
    monkeypatch.setattr(pg.time, "sleep", lambda seconds: sleeps.append(seconds))
    assert pg._wait_cpu_steady_state() == 0.0
    assert sleeps == [], "second warm call must not sleep"
    assert pg._CPU_WARM_UNTIL == deadline, "second warm call must not move the deadline"


def test_cpu_calibration_steady_discards_boost_fast_reading(monkeypatch) -> None:
    seq = iter([34.0, 34.0, 34.0, 52.0, 52.0, 54.0])
    waited = []
    monkeypatch.setattr(pg, "_cpu_calibration_ms", lambda: next(seq))
    monkeypatch.setattr(pg, "_wait_cpu_steady_state",
                        lambda extra_s=None: waited.append(extra_s) or 0.0)
    assert pg._cpu_calibration_steady_ms(ref_cpu=52.0) == 52.0
    assert waited == [None, pg._CPU_CALIB_WARMUP_S]


def test_cpu_calibration_steady_keeps_slow_median_without_extra_wait(monkeypatch) -> None:
    seq = iter([52.0, 51.0, 54.0])
    waited = []
    monkeypatch.setattr(pg, "_cpu_calibration_ms", lambda: next(seq))
    monkeypatch.setattr(pg, "_wait_cpu_steady_state",
                        lambda extra_s=None: waited.append(extra_s) or 0.0)
    assert pg._cpu_calibration_steady_ms(ref_cpu=52.0) == 52.0
    assert waited == [None]
