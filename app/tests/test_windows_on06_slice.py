"""ON-06 G-06 freshness read-only vertical slice tests.

All stores are isolated under pytest tmp_path.  No test writes production
GATES/SELF_AUDIT/gates.json, runs run_gates.py, or writes a real release.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "on06_slice.py"


def _load_slice():
    spec = importlib.util.spec_from_file_location("on06_slice_for_tests", str(SCRIPT))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m = _load_slice()


def _wrappers(store, subject):
    return {
        "cli": m.state_wrapper(store, subject, "cli"),
        "audit": m.audit_wrapper(store, subject),
        "ui": m.ui_wrapper(store, subject),
    }


def _assert_views(wrappers, state, eligibility):
    cmp = m.compare_wrappers(wrappers, expect_state=state, expect_eligibility=eligibility,
                             require_equal_view_digest=True)
    assert cmp["ok"], cmp["problems"]
    for name in ("cli", "audit", "ui"):
        assert wrappers[name]["view"]["state"] == state
        assert wrappers[name]["view"]["eligibility_now"] == eligibility
    return cmp


def _pass_store(tmp_path, label="t-pass", mode="pass"):
    store = m.init_store(ROOT, tmp_path / "store")
    inputs = m.make_fixture_inputs(label, mode)
    subject = m.subject_ref_for_inputs(inputs)
    run = m.run_fixture(store, inputs)
    adj = m.record_adjudication(store, subject)
    return store, subject, run, adj


def _rewrite_definition(store, *, bump_version=False, same_version_change=False, note="variant"):
    body = copy.deepcopy(store.authority["gates"][0]["definition"])
    if bump_version:
        body["version"] = int(body["version"]) + 1
    if same_version_change:
        body["fixture_variant"] = note
    new_auth = m.build_authority([body], store.authority["actors"])
    return m._replace_authority_for_fixture(store, new_auth)


def test_cold_start_is_unknown_no_adjudication_across_consumers(tmp_path):
    store = m.init_store(ROOT, tmp_path / "store")
    subject = m.subject_ref_for_inputs(m.make_fixture_inputs("cold"))
    wrappers = _wrappers(store, subject)
    cmp = _assert_views(wrappers, "UNKNOWN", "incomplete")
    for name in ("cli", "audit", "ui"):
        assert wrappers[name]["view"]["reason_code"] == "NO_ADJUDICATION"
    assert wrappers["ui"]["ui"]["primary_label"] == "UNKNOWN／未知"
    # state --consumer cli/audit/ui calls the same read model and gets the same digest
    for consumer in ("audit", "ui"):
        assert m.state_wrapper(store, subject, consumer)["view_digest"] == wrappers["cli"]["view_digest"]
    assert cmp["view_digest"] == wrappers["cli"]["view_digest"]


def test_pass_fixture_eligible_and_release_needs_named_owner(tmp_path):
    store, subject, run, adj = _pass_store(tmp_path)
    assert run["exit_code"] == 0 and run["outcome"] == "pass"
    assert adj["outcome"] == "pass"
    wrappers = _wrappers(store, subject)
    _assert_views(wrappers, "PASS", "eligible")
    assert m.release_status(store, subject)["status"] == "not_decided"
    with pytest.raises(m.SliceError) as err:
        m.record_release(store, subject, "released", m.EXECUTOR_ACTOR, "not release owner")
    assert err.value.code == "UNAUTHORIZED_RELEASE_ACTOR"
    rec = m.record_release(store, subject, "released", m.RELEASE_OWNER_ACTOR, "isolated fixture")
    assert rec["decision"] == "released"
    rs = m.release_status(store, subject)
    assert rs["status"] == "released" and rs["released"] is True
    _assert_views(_wrappers(store, subject), "PASS", "eligible")


def test_run_alone_never_adjudicates_itself(tmp_path):
    store = m.init_store(ROOT, tmp_path / "store")
    inputs = m.make_fixture_inputs("pass-but-unadjudicated")
    subject = m.subject_ref_for_inputs(inputs)
    run = m.run_fixture(store, inputs)
    assert run["outcome"] == "pass"
    view = m.state_wrapper(store, subject, "cli")["view"]
    assert view["state"] == "UNKNOWN" and view["reason_code"] == "NO_ADJUDICATION"
    assert view["eligibility_now"] != "eligible"


def test_fail_fixture_blocks_released_and_allows_withheld(tmp_path):
    store = m.init_store(ROOT, tmp_path / "store")
    inputs = m.make_fixture_inputs("t-fail", "fail")
    subject = m.subject_ref_for_inputs(inputs)
    run = m.run_fixture(store, inputs)
    assert run["exit_code"] == 1 and run["outcome"] == "fail"
    adj = m.record_adjudication(store, subject)
    assert adj["outcome"] == "fail"
    wrappers = _wrappers(store, subject)
    _assert_views(wrappers, "FAIL", "blocked")
    assert wrappers["ui"]["ui"]["primary_label"] == "FAIL／阻断"
    with pytest.raises(m.SliceError) as err:
        m.record_release(store, subject, "released", m.RELEASE_OWNER_ACTOR, "must block")
    assert err.value.code == "RELEASE_BLOCKED"
    m.record_release(store, subject, "withheld", m.RELEASE_OWNER_ACTOR, "fixture FAIL blocks")
    rs = m.release_status(store, subject)
    assert rs["status"] == "withheld" and rs["released"] is False
    _assert_views(_wrappers(store, subject), "FAIL", "blocked")


def test_evaluator_exit2_is_error_blocked(tmp_path):
    store = m.init_store(ROOT, tmp_path / "store")
    inputs = m.make_fixture_inputs("t-error", "error")
    subject = m.subject_ref_for_inputs(inputs)
    run = m.run_fixture(store, inputs)
    assert run["exit_code"] == 2 and run["outcome"] == "error"
    adj = m.record_adjudication(store, subject)
    assert adj["outcome"] == "error"
    _assert_views(_wrappers(store, subject), "ERROR", "blocked")


def test_stale_subject_uses_old_admissible_adjudication_only_for_stale(tmp_path):
    store = m.init_store(ROOT, tmp_path / "store")
    old_inputs = m.make_fixture_inputs("stale-old")
    old_subject = m.subject_ref_for_inputs(old_inputs)
    m.run_fixture(store, old_inputs)
    m.record_adjudication(store, old_subject)
    _assert_views(_wrappers(store, old_subject), "PASS", "eligible")
    new_inputs = m.make_fixture_inputs("stale-new")
    new_subject = m.subject_ref_for_inputs(new_inputs)
    assert new_subject != old_subject
    wrappers = _wrappers(store, new_subject)
    _assert_views(wrappers, "STALE", "stale")
    v = wrappers["cli"]["view"]
    assert v["reason_code"] == "SUBJECT_CHANGED"
    assert v["prior_subject"] == old_subject
    assert m.state_wrapper(store, old_subject, "cli")["view"]["state"] == "PASS"


def test_gate_definition_digest_mismatch_same_version_is_conflict(tmp_path):
    store, subject, _, _ = _pass_store(tmp_path, "t-digest-mismatch")
    _assert_views(_wrappers(store, subject), "PASS", "eligible")
    store = _rewrite_definition(store, same_version_change=True, note="same-version-changed")
    wrappers = _wrappers(store, subject)
    _assert_views(wrappers, "CONFLICT", "blocked")
    assert wrappers["cli"]["view"]["reason_code"] == "DEFINITION_DIGEST_MISMATCH"


def test_legal_definition_version_bump_is_unknown_not_stale(tmp_path):
    store, subject, _, _ = _pass_store(tmp_path, "t-bump")
    _assert_views(_wrappers(store, subject), "PASS", "eligible")
    store = _rewrite_definition(store, bump_version=True, note="legal-bump")
    wrappers = _wrappers(store, subject)
    _assert_views(wrappers, "UNKNOWN", "incomplete")
    assert wrappers["cli"]["view"]["reason_code"] == "NO_ADJUDICATION_CURRENT_DEFINITION"


def test_missing_evidence_blob_is_unknown_not_pass(tmp_path):
    store, subject, run, _ = _pass_store(tmp_path, "t-missing-ev")
    _assert_views(_wrappers(store, subject), "PASS", "eligible")
    (store.blobs / run["evidence_id"][len("ev:sha256:"):]).unlink()
    wrappers = _wrappers(store, subject)
    _assert_views(wrappers, "UNKNOWN", "incomplete")
    assert wrappers["cli"]["view"]["reason_code"] == "EVIDENCE_OR_EVALUATOR_UNAVAILABLE"
    assert m.release_status(store, subject)["released"] is False


def test_missing_evaluator_blob_is_unknown(tmp_path):
    store, subject, _, _ = _pass_store(tmp_path, "t-missing-eval")
    _assert_views(_wrappers(store, subject), "PASS", "eligible")
    (store.blobs / m._hex_of(m.EVALUATOR_RAW_SHA256)).unlink()
    wrappers = _wrappers(store, subject)
    _assert_views(wrappers, "UNKNOWN", "incomplete")
    assert wrappers["cli"]["view"]["reason_code"] == "EVIDENCE_OR_EVALUATOR_UNAVAILABLE"


def test_tampered_evidence_bytes_is_conflict(tmp_path):
    store, subject, run, _ = _pass_store(tmp_path, "t-tamper")
    _assert_views(_wrappers(store, subject), "PASS", "eligible")
    target = store.blobs / run["evidence_id"][len("ev:sha256:"):]
    raw = target.read_bytes()
    target.write_bytes(bytes([raw[0] ^ 0xFF]) + raw[1:])
    wrappers = _wrappers(store, subject)
    _assert_views(wrappers, "CONFLICT", "blocked")
    assert wrappers["cli"]["view"]["reason_code"] == "EVIDENCE_INTEGRITY_INVALID"


def test_conflicting_adjudication_is_conflict_not_last_write_wins(tmp_path):
    store = m.init_store(ROOT, tmp_path / "store")
    inputs = m.make_fixture_inputs("t-conflict", "fail")
    subject = m.subject_ref_for_inputs(inputs)
    m.run_fixture(store, inputs)
    original = m.record_adjudication(store, subject)
    _assert_views(_wrappers(store, subject), "FAIL", "blocked")
    extra = m._append_opposing_adjudication(store, subject)
    assert original["adjudication_id"] != extra["adjudication_id"]
    wrappers = _wrappers(store, subject)
    _assert_views(wrappers, "CONFLICT", "blocked")
    assert wrappers["cli"]["view"]["state"] != "PASS"
    assert wrappers["cli"]["view"]["reason_code"] in (
        "ADJUDICATION_RECOMPUTE_MISMATCH", "CONTRADICTORY_ADJUDICATIONS", "INADMISSIBLE_ADJUDICATION")
    entries = m.read_ledger(store)
    ids = [e["body"]["adjudication_id"] for e in entries if e["kind"] == "adjudication.recorded"]
    assert original["adjudication_id"] in ids and extra["adjudication_id"] in ids


def test_tampered_ledger_is_conflict_ledger_invalid(tmp_path):
    store, subject, _, _ = _pass_store(tmp_path, "t-ledger-tamper")
    _assert_views(_wrappers(store, subject), "PASS", "eligible")
    raw = store.ledger_path.read_bytes()
    # flip one byte in the first record after the canonical JSON starts
    store.ledger_path.write_bytes(raw.replace(b'"status"', b'"statuz"', 1) if b'"status"' in raw else raw[:-2] + b"x\n")
    view = m.state_wrapper(store, subject, "cli")["view"]
    assert view["state"] == "CONFLICT" and view["reason_code"] == "LEDGER_INVALID"
    assert view["eligibility_now"] == "blocked"


def test_ui_view_model_is_read_only_non_window_projection():
    spec = importlib.util.spec_from_file_location(
        "on06_ui_view_for_tests", str(ROOT / "desktop" / "src" / "core" / "on06_g06_readonly_view.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    view = {
        "schema": "nf-on06-state-view/1", "ledger_id": "ldg:on06-g06",
        "prefix": {"seq": 3, "head_digest": "sha256:" + "a" * 64, "ledger_digest": "sha256:" + "b" * 64},
        "authority_digest": "sha256:" + "c" * 64,
        "gate_ref": {"id": "gate:windows-iade:g06-freshness", "version": 1, "digest": "sha256:" + "d" * 64},
        "subject": {"kind": "g06-freshness-input/1", "digest": "sha256:" + "e" * 64},
        "state": "FAIL", "eligibility_now": "blocked", "reason_code": None,
    }
    vd = "sha256:" + "f" * 64
    out = module.project(view, vd)
    assert out["readonly"] is True and out["can_write"] is False and out["blocked"] is True
    assert out["primary_label"] == "FAIL／阻断"
    assert out["trace"]["ledger_seq"] == 3 and out["trace"]["view_digest"] == vd
    text = json.dumps(out, ensure_ascii=False)
    assert "已通过" not in text and "可发布" not in text
    # unknown state / eligibility is fail-closed, never eligible
    bad = module.project({"state": "WHAT", "eligibility_now": "eligible"}, vd)
    assert bad["blocked"] is True and bad["known_state"] is False


def test_cli_cold_start_chain(tmp_path):
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PATH": __import__("os").environ.get("PATH", "")}
    store = tmp_path / "store"
    r = subprocess.run([sys.executable, str(SCRIPT), "init", "--store", str(store), "--root", str(ROOT), "--json"],
                       capture_output=True, timeout=120, env=env)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    subject_file = tmp_path / "S.json"
    r = subprocess.run([sys.executable, str(SCRIPT), "capture", "--root", str(ROOT), "--out", str(subject_file), "--json"],
                       capture_output=True, timeout=120, env=env)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    outputs = {}
    for name, extra in (
            ("cli", ["state", "--consumer", "cli"]),
            ("audit", ["audit"]),
            ("ui", ["ui-probe"]),
    ):
        r = subprocess.run([sys.executable, str(SCRIPT), *extra, "--store", str(store),
                            "--subject-file", str(subject_file), "--json"],
                           capture_output=True, timeout=180, env=env)
        assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
        path = tmp_path / (name + ".json")
        path.write_bytes(r.stdout)
        outputs[name] = str(path)
    r = subprocess.run([sys.executable, str(SCRIPT), "compare", "--cli", outputs["cli"],
                        "--audit", outputs["audit"], "--ui", outputs["ui"],
                        "--expect-state", "UNKNOWN", "--expect-eligibility", "incomplete",
                        "--require-equal-view-digest", "--json"],
                       capture_output=True, timeout=120, env=env)
    assert r.returncode == 0, r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
    cmp = json.loads(r.stdout.decode("utf-8"))
    assert cmp["ok"] is True and cmp["state"] == "UNKNOWN"
    assert cmp["consumers"] == ["cli", "audit", "ui"]


def test_acceptance_matrix_ok(tmp_path):
    summary = m.run_acceptance(ROOT, tmp_path / "acceptance-work")
    assert summary["ok"] is True, [c for c in summary["cases"] if not c.get("ok")]
    names = {c["name"] for c in summary["cases"]}
    for expected in ("cold_start_unknown", "pass_fixture_eligible", "fail_fixture_blocked",
                     "evaluator_error_blocked", "stale_subject", "gate_digest_mismatch_conflict",
                     "definition_bump_unknown", "missing_evidence_unknown", "tampered_evidence_conflict",
                     "missing_evaluator_unknown", "conflicting_adjudications_conflict", "real_snapshot"):
        assert expected in names, expected
    assert summary["failed"] == []
