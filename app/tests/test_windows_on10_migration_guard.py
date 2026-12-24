"""ON-10 migration guard tests (read-only checks; no production files written).

Positive / negative cases for scripts/on10_migration_guard.py.  All stores,
control logs and claim sources live under pytest tmp_path; production
GATES/SELF_AUDIT/baseline/verify are never written.  Tests only read the real
scripts/on06_slice.py evaluator pin through init_store().
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "on10_migration_guard.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("on10_migration_guard_for_tests", str(SCRIPT))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


g = _load_guard()
m = g.slice_mod


# ---------------------------------------------------------------------------
# Fixtures: one PASS store and one FAIL store, both isolated under tmp_path.
# ---------------------------------------------------------------------------
def _make_store(base: Path, label: str, mode: str):
    store = m.init_store(ROOT, base / "store")
    inputs = m.make_fixture_inputs(label, mode)
    subject = m.subject_ref_for_inputs(inputs)
    m.run_fixture(store, inputs)
    m.record_adjudication(store, subject)
    view = m.state_wrapper(store, subject, "cli")["view"]
    expected = "PASS" if mode == "pass" else "FAIL"
    assert view["state"] == expected, view
    return {"store": base / "store", "subject": subject}


@pytest.fixture(scope="module")
def pass_data(tmp_path_factory):
    base = tmp_path_factory.mktemp("on10-pass")
    return _make_store(base, "on10-pass", "pass")


@pytest.fixture(scope="module")
def fail_data(tmp_path_factory):
    base = tmp_path_factory.mktemp("on10-fail")
    return _make_store(base, "on10-fail", "fail")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _env(src_store: Path, root: Path, subject: dict) -> dict:
    root = Path(root)
    dst = root / "store"
    if not dst.exists():
        shutil.copytree(src_store, dst)
    store = m.load_store(dst)
    entries = m.read_ledger(store)
    prefix = m.ledger_prefix(entries)
    gate = next(x for x in store.authority["gates"] if x.get("lifecycle") == "active")
    gate_ref = {
        "id": gate["definition"]["id"],
        "version": gate["definition"]["version"],
        "digest": gate["definition_digest"],
    }
    return {
        "root": root,
        "store": dst,
        "subject": subject,
        "prefix": prefix,
        "gate_ref": gate_ref,
        "authority_digest": store.authority_digest,
    }


def _write_legacy(root: Path, text='{"status":"PASS","head":"old"}') -> Path:
    p = root / "legacy.json"
    p.write_text(text, encoding="utf-8")
    return p


def _make_claim(root: Path, *, legacy_id="legacy:gates:status", raw_value="PASS",
                path="legacy.json", pointer="status", **overrides) -> dict:
    src = root / path
    claim = {
        "legacy_id": legacy_id,
        "source": {"path": path, "pointer": pointer},
        "claim_type": "producer_self_report",
        "raw_value": raw_value,
        "legacy_head": "a1194815b5fc54be1f2263ff501521cf1396e07b",
        "captured_at": "2026-12-25T01:00:00Z",
        "producer_reported": True,
        "read_only": True,
        "disposition": "F0_claim",
        "subject_relation": "unknown",
        "owner": "owner-alice",
        "raw_sha256": "sha256:" + hashlib.sha256(src.read_bytes()).hexdigest() if src.exists() else None,
    }
    claim.update(overrides)
    return claim


def _add(events: list, sid: str, kind: str, body: dict, *, by="owner-alice") -> dict:
    entry = {
        "schema": g.CONTROL_SCHEMA,
        "seq": len(events) + 1,
        "prev": events[-1]["entry_digest"] if events else g.GENESIS,
        "at": "2026-12-25T01:00:00Z",
        "by": by,
        "slice": sid,
        "kind": kind,
        "body": body,
    }
    entry["entry_digest"] = g._entry_digest(entry)
    events.append(entry)
    return entry


def _write_control(path: Path, events: list) -> Path:
    raw = b"\n".join(m.canon(e) for e in events) + b"\n"
    path.write_bytes(raw)
    return path


def _base_events(env: dict, claims: list, sid: str = "g06-freshness") -> list:
    events: list = []
    _add(events, sid, "slice.declared", {
        "gate_ref": env["gate_ref"],
        "ledger_id": m.LEDGER_ID,
        "owner": "owner-alice",
        "legacy_claims": claims,
    })
    _add(events, sid, "shadow.enabled", {
        "ledger_store": "store",
        "authority_digest": env["authority_digest"],
        "anchor": env["prefix"],
        "owner": "owner-alice",
        "enablement_ref": "enablement:on10:test",
        "subject": env["subject"],
    })
    return events


def _open_event(events: list, env: dict, consumers: dict, *, sid="g06-freshness",
                window_id="win-on10-1", extra: dict | None = None) -> dict:
    body = {
        "window_id": window_id,
        "owner": "owner-alice",
        "authority_digest": env["authority_digest"],
        "anchor": env["prefix"],
        "subject": env["subject"],
        "consumers": [{"id": cid, "mode": mode} for cid, mode in consumers.items()],
        "evidence": [{"kind": "cutover_approval", "ref": "owner://on10/approve"}],
    }
    if extra:
        body.update(extra)
    _add(events, sid, "window.opened", body)
    return events[-1]


def _switch(events: list, consumer: str, *, sid="g06-freshness", window_id="win-on10-1", to="canonical"):
    _add(events, sid, "consumer.switched", {
        "window_id": window_id, "consumer": consumer, "to": to,
    })
    return events[-1]


def _close_event(events: list, env: dict, *, sid="g06-freshness", window_id="win-on10-1",
                 legacy_dispositions=None, evidence=None, closed_by="owner-alice"):
    if legacy_dispositions is None:
        legacy_dispositions = {"legacy:gates:status": "F1_not_decision_input",
                               "legacy:timeline:done": "permanently_noncanonical"}
    if evidence is None:
        evidence = [
            {"kind": "test", "ref": "app/tests/test_windows_on10_migration_guard.py"},
            {"kind": "code_scan", "ref": "scripts/on10_migration_guard.py"},
        ]
    _add(events, sid, "window.closed", {
        "window_id": window_id,
        "closed_by": closed_by,
        "anchor": env["prefix"],
        "evidence": evidence,
        "legacy_dispositions": legacy_dispositions,
    })
    return events[-1]


def _retire_event(events: list, env: dict, *, sid="g06-freshness", legacy_dispositions=None):
    if legacy_dispositions is None:
        legacy_dispositions = {"legacy:gates:status": "F2_archived_readonly",
                               "legacy:timeline:done": "permanently_noncanonical"}
    _add(events, sid, "slice.retired", {
        "owner": "owner-alice",
        "archive_ref": {"path": "archive-manifest.json", "sha256": "sha256:" + "1" * 64},
        "anchor": env["prefix"],
        "legacy_dispositions": legacy_dispositions,
    })
    return events[-1]


def _claims(env: dict) -> list:
    _write_legacy(env["root"])
    return [
        _make_claim(env["root"]),
        _make_claim(env["root"], legacy_id="legacy:timeline:done", raw_value="done",
                    pointer="timeline.task.status", claim_type="coordination_claim",
                    disposition="permanently_noncanonical"),
    ]


def _run(env: dict, events: list, *, name="control.jsonl", subject_file=None):
    control = _write_control(env["root"] / name, events)
    if subject_file is None:
        subject_file = env["root"] / "subject.json"
        subject_file.write_text(json.dumps(env["subject"]), encoding="utf-8")
    return g.check_guard(env["root"], control, subject_file)


def _codes(report: dict) -> set:
    return {v["code"] for v in report["violations"]}


def _full_pass_events(env: dict, claims: list | None = None) -> list:
    claims = claims if claims is not None else _claims(env)
    events = _base_events(env, claims)
    _open_event(events, env, {"ci": "native_legacy", "release": "canonical"})
    _switch(events, "ci")
    _close_event(events, env)
    _retire_event(events, env)
    return events


def _tree_hash(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


# ---------------------------------------------------------------------------
# Positive cases
# ---------------------------------------------------------------------------
def test_default_no_control_is_legacy_claim_only(tmp_path):
    report = g.check_guard(tmp_path)
    assert report["guard_ok"] is True
    assert report["authority"] == "legacy_claim_only"
    assert report["decision"] == "no_canonical_authority"
    assert report["canonical_authority_present"] is False
    assert report["migration_complete"] is False
    assert report["slices"] == {}
    assert report["violations"] == [] and report["conflicts"] == []
    assert any(f["code"] == "NO_CONTROL_RECORD" for f in report["legacy_findings"])
    reg = report["frozen_claim_registry"]
    assert len(reg) >= 12
    for item in reg:
        assert item["read_only"] is True
        assert item["producer_reported"] is True
        assert item["never_was"] is True
        assert item["claim_type"] in g.CLAIM_TYPES
        assert item["disposition"] in g.DISPOSITIONS


def test_registry_freezes_timeline_done_audit_partial_and_gates_status():
    by_id = {x["legacy_id"]: x for x in g.FROZEN_CLAIM_REGISTRY}
    assert by_id["legacy:timeline:done"]["claim_type"] == "coordination_claim"
    assert by_id["legacy:timeline:done"]["never_was"] is True
    assert by_id["legacy:audit:score"]["claim_type"] == "producer_self_report"
    assert by_id["legacy:audit:score"]["never_was"] is True
    assert by_id["legacy:gates:status"]["claim_type"] == "producer_self_report"
    assert by_id["legacy:gates:status"]["never_was"] is True
    assert "partial" in by_id["legacy:audit:score"]["pointer"]
    assert "done" in by_id["legacy:timeline:done"]["pointer"]
    assert by_id["legacy:gates_definitions"]["claim_type"] == "definition_candidate"


def test_positive_full_lifecycle_passes_and_is_read_only(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    events = _full_pass_events(env)
    control = _write_control(tmp_path / "control.jsonl", events)
    subject_file = tmp_path / "subject.json"
    subject_file.write_text(json.dumps(env["subject"]), encoding="utf-8")
    before = _tree_hash(tmp_path)
    report = g.check_guard(tmp_path, control, subject_file)
    after = _tree_hash(tmp_path)
    assert after == before, "guard must not modify control, store, blobs, claims or subject"
    assert report["guard_ok"] is True, report["violations"]
    assert report["violations"] == [] and report["conflicts"] == []
    assert report["authority"] == "canonical_ledger"
    assert report["migration_complete"] is True
    assert report["active_windows"] == []
    assert report["decision"] == "canonical_pass_only"
    s = report["slices"]["g06-freshness"]
    assert s["mode"] == "retired"
    assert s["decision_authority"] == "canonical_ledger"
    assert s["decision"] == "canonical_pass"
    assert s["canonical"]["state"] == "PASS"
    assert s["canonical"]["eligibility_now"] == "eligible"
    assert s["canonical"]["subject_matches_declared"] is True
    assert s["window"]["open"] is False
    assert s["window"]["consumers"] == {"ci": "canonical", "release": "canonical"}
    assert s["legacy_dispositions"]["legacy:gates:status"] == "F2_archived_readonly"
    assert s["legacy_claims"][0]["canonical_state"] == "PASS"
    assert s["legacy_claims"][0]["read_only"] is True
    assert s["legacy_claims"][0]["legacy_vs_canonical"] == "matches"
    assert s["legacy_claims"][1]["legacy_vs_canonical"] == "not_comparable"
    # basis (D6) present on every canonical result
    basis = s["canonical"]["basis"]
    assert basis["gate_ref"] and basis["subject"] and basis["ledger_id"]
    assert basis["prefix"]["seq"] == env["prefix"]["seq"]
    assert basis["evidence_set_digest"] and basis["adjudication_ids"]
    assert basis["reason_code"] is None


# ---------------------------------------------------------------------------
# Negative cases: claims / auto-promotion
# ---------------------------------------------------------------------------
def test_claim_upgrade_to_was_is_rejected(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    _write_legacy(env["root"])
    bad1 = _make_claim(env["root"], legacy_id="legacy:gates:status", was=True)
    bad2 = _make_claim(env["root"], legacy_id="legacy:timeline:done", raw_value="done",
                       pointer="timeline.task.status", canonical_state="PASS")
    events = _base_events(env, [bad1, bad2])
    report = _run(env, events)
    assert report["guard_ok"] is False
    codes = _codes(report)
    assert "CLAIM_UPGRADED_TO_WAS" in codes
    assert report["decision"] == "fail_closed"
    # the canonical query was never replaced by the claim
    s = report["slices"]["g06-freshness"]
    assert s["mode"] != "retired"


def test_claim_requires_read_only_producer_report_and_no_verdict_fields(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    _write_legacy(env["root"])
    bad = _make_claim(env["root"], read_only=False, producer_reported=False, verdict="PASS")
    report = _run(env, _base_events(env, [bad]))
    assert report["guard_ok"] is False
    codes = _codes(report)
    assert "CLAIM_NOT_READ_ONLY" in codes
    assert "CLAIM_NOT_PRODUCER_REPORTED" in codes
    assert "CLAIM_UPGRADED_TO_WAS" in codes


def test_legacy_json_with_canonical_field_is_detected(tmp_path):
    gates = tmp_path / "app" / "results" / "GATES.json"
    gates.parent.mkdir(parents=True)
    gates.write_text(json.dumps({"schema": "nf-app-gates/1", "results": [{"status": "PASS", "was": True}]}),
                     encoding="utf-8")
    report = g.check_guard(tmp_path)
    assert report["guard_ok"] is False
    assert "LEGACY_CONTAINS_CANONICAL_FIELD" in _codes(report)
    assert report["decision"] == "fail_closed"


# ---------------------------------------------------------------------------
# Negative cases: state machine / window rules
# ---------------------------------------------------------------------------
def test_window_requires_shadow_and_shadow_requires_ledger(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    claims = _claims(env)
    events: list = []
    _add(events, "g06-freshness", "slice.declared", {
        "gate_ref": env["gate_ref"], "ledger_id": m.LEDGER_ID,
        "owner": "owner-alice", "legacy_claims": claims,
    })
    _open_event(events, env, {"ci": "canonical"})
    report = _run(env, events)
    assert report["guard_ok"] is False
    assert "TRANSITION_INVALID" in _codes(report)
    assert report["slices"]["g06-freshness"]["mode"] == "legacy_claim"
    assert report["active_windows"] == []
    assert report["canonical_authority_present"] is False

    # shadow.enabled with missing ledger_store must not silently become shadow
    events2 = _base_events(env, claims)
    events2[1]["body"].pop("ledger_store")
    events2[1]["entry_digest"] = g._entry_digest({k: v for k, v in events2[1].items() if k != "entry_digest"})
    report2 = _run(env, events2, name="control2.jsonl")
    assert report2["guard_ok"] is False
    assert report2["slices"]["g06-freshness"]["mode"] == "legacy_claim"
    assert "EVENT_FIELD_INVALID" in _codes(report2)


def test_window_close_requires_all_consumers_canonical(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    claims = _claims(env)
    events = _base_events(env, claims)
    _open_event(events, env, {"ci": "native_legacy", "release": "canonical"})
    _close_event(events, env)
    report = _run(env, events)
    assert report["guard_ok"] is False
    assert "WINDOW_CLOSE_CONSUMERS_NOT_CANONICAL" in _codes(report)
    assert report["slices"]["g06-freshness"]["mode"] == "cutover_open"
    assert report["slices"]["g06-freshness"]["window"]["open"] is True
    assert len(report["active_windows"]) == 1


def test_consumer_switch_is_monotonic_and_only_manifest_consumers(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    claims = _claims(env)
    events = _base_events(env, claims)
    _open_event(events, env, {"ci": "native_legacy", "release": "canonical"})
    _switch(events, "ci")
    _switch(events, "ci", to="native_legacy")
    _switch(events, "rogue")
    report = _run(env, events)
    assert report["guard_ok"] is False
    codes = _codes(report)
    assert "CONSUMER_REVERT_FORBIDDEN" in codes
    assert "CONSUMER_NOT_IN_MANIFEST" in codes
    s = report["slices"]["g06-freshness"]
    assert s["window"]["consumers"]["ci"] == "canonical"
    assert "rogue" not in s["window"]["consumers"]


def test_consumer_fallback_or_merge_declarations_are_rejected(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    claims = _claims(env)
    events = _base_events(env, claims)
    _add(events, "g06-freshness", "window.opened", {
        "window_id": "win-on10-1", "owner": "owner-alice",
        "authority_digest": env["authority_digest"], "anchor": env["prefix"],
        "subject": env["subject"],
        "consumers": [
            {"id": "ci", "mode": "canonical", "fallback": "legacy"},
            {"id": "release", "mode": "canonical", "merge": "or"},
        ],
        "evidence": [{"kind": "cutover_approval", "ref": "owner://on10/approve"}],
    })
    report = _run(env, events)
    assert report["guard_ok"] is False
    codes = _codes(report)
    assert "FALLBACK_DECLARED" in codes
    assert "SOURCE_MERGE_DECLARED" in codes
    assert report["slices"]["g06-freshness"]["mode"] == "shadow"


def test_close_requires_proof_owner_and_legacy_downgrade(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    claims = _claims(env)
    events = _base_events(env, claims)
    _open_event(events, env, {"ci": "canonical", "release": "canonical"})
    _add(events, "g06-freshness", "window.closed", {
        "window_id": "win-on10-1",
        "closed_by": "",
        "anchor": env["prefix"],
        "evidence": [],
        "legacy_dispositions": {"legacy:gates:status": "F0_claim"},
    })
    report = _run(env, events)
    assert report["guard_ok"] is False
    codes = _codes(report)
    assert "WINDOW_CLOSE_OWNER_MISSING" in codes
    assert "WINDOW_CLOSE_EVIDENCE_MISSING" in codes
    assert "WINDOW_CLOSE_LEGACY_DISPOSITION_MISSING" in codes
    assert report["slices"]["g06-freshness"]["mode"] == "cutover_open"


def test_multiple_active_windows_are_rejected(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    claims = _claims(env)
    events = _base_events(env, claims, sid="g06-freshness")
    # second slice in shadow on the same isolated store (test fixture only)
    _add(events, "g06-other", "slice.declared", {
        "gate_ref": env["gate_ref"], "ledger_id": m.LEDGER_ID,
        "owner": "owner-alice", "legacy_claims": claims,
    })
    _add(events, "g06-other", "shadow.enabled", {
        "ledger_store": "store", "authority_digest": env["authority_digest"],
        "anchor": env["prefix"], "owner": "owner-alice",
        "enablement_ref": "enablement:on10:test", "subject": env["subject"],
    })
    _open_event(events, env, {"ci": "canonical"}, sid="g06-freshness", window_id="win-A")
    _open_event(events, env, {"ci": "canonical"}, sid="g06-other", window_id="win-B")
    report = _run(env, events)
    assert report["guard_ok"] is False
    assert "MULTIPLE_ACTIVE_WINDOWS" in _codes(report)
    assert [w["window_id"] for w in report["active_windows"]] == ["win-A"]
    assert report["slices"]["g06-other"]["mode"] == "shadow"


def test_retire_requires_closed_window_and_f2(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    claims = _claims(env)
    events = _base_events(env, claims)
    _open_event(events, env, {"ci": "canonical", "release": "canonical"})
    _retire_event(events, env)
    report = _run(env, events, name="control-open-retire.jsonl")
    assert "RETIRE_REQUIRES_CLOSED_WINDOW" in _codes(report)
    assert report["slices"]["g06-freshness"]["mode"] == "cutover_open"

    events2 = _base_events(env, claims)
    _open_event(events2, env, {"ci": "canonical", "release": "canonical"})
    _close_event(events2, env)
    _retire_event(events2, env, legacy_dispositions={
        "legacy:gates:status": "F1_not_decision_input",
        "legacy:timeline:done": "permanently_noncanonical",
    })
    report2 = _run(env, events2, name="control-f1-retire.jsonl")
    assert "RETIRE_REQUIRES_F2" in _codes(report2)
    assert report2["slices"]["g06-freshness"]["mode"] == "cutover_closed"


# ---------------------------------------------------------------------------
# Negative cases: canonical conflict / fail-closed / no legacy fallback
# ---------------------------------------------------------------------------
def test_canonical_fail_blocks_and_legacy_pass_is_finding_not_was(fail_data, tmp_path):
    env = _env(fail_data["store"], tmp_path, fail_data["subject"])
    claims = _claims(env)  # legacy claim raw_value is PASS
    events = _full_pass_events(env, claims)
    report = _run(env, events)
    assert report["guard_ok"] is True, report["violations"]
    assert report["decision"] == "blocked"
    assert report["migration_complete"] is True
    s = report["slices"]["g06-freshness"]
    assert s["mode"] == "retired"
    assert s["canonical"]["state"] == "FAIL"
    assert s["canonical"]["eligibility_now"] == "blocked"
    assert s["decision"] == "blocked"
    assert s["legacy_claims"][0]["legacy_vs_canonical"] == "differs"
    assert s["legacy_claims"][0]["canonical_state"] == "FAIL"
    div = [f for f in report["legacy_findings"] if f["code"] == "LEGACY_CANONICAL_DIVERGENCE"]
    assert div and div[0]["legacy_value"] == "PASS" and div[0]["canonical_state"] == "FAIL"


def test_subject_drift_blocks_with_stale_not_old_pass(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    claims = _claims(env)
    events = _base_events(env, claims)
    _open_event(events, env, {"ci": "canonical", "release": "canonical"})
    other = m.subject_ref_for_inputs(m.make_fixture_inputs("on10-other-subject"))
    assert other != env["subject"]
    other_file = tmp_path / "other-subject.json"
    other_file.write_text(json.dumps(other), encoding="utf-8")
    control = _write_control(tmp_path / "control.jsonl", events)
    report = g.check_guard(tmp_path, control, other_file)
    assert report["guard_ok"] is True
    assert report["decision"] == "blocked"
    s = report["slices"]["g06-freshness"]
    assert s["canonical"]["state"] == "STALE"
    assert s["canonical"]["eligibility_now"] == "stale"
    assert s["canonical"]["subject_matches_declared"] is False
    assert s["decision"] == "blocked"
    assert s["canonical"]["state"] != "PASS"


def test_tampered_evidence_blob_conflict_blocks_without_legacy_fallback(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    claims = _claims(env)
    events = _base_events(env, claims)
    _open_event(events, env, {"ci": "canonical", "release": "canonical"})
    # tamper the content-addressed evidence blob after the control anchors were written
    entries = m.read_ledger(m.load_store(env["store"]))
    ev_body = next(e["body"] for e in entries if e["kind"] == "evidence.recorded")
    hexpart = ev_body["evidence_id"][len("ev:sha256:"):]
    blob = env["store"] / "blobs" / hexpart
    blob.write_bytes(blob.read_bytes() + b"tampered")
    report = _run(env, events)
    assert report["guard_ok"] is False
    assert report["conflicts"], "canonical conflict must be recorded"
    assert report["conflicts"][0]["reason_code"] == "EVIDENCE_INTEGRITY_INVALID"
    assert report["decision"] == "fail_closed"
    s = report["slices"]["g06-freshness"]
    assert s["mode"] == "cutover_open"
    assert s["canonical"]["state"] == "CONFLICT"
    assert s["canonical"]["eligibility_now"] == "blocked"
    assert s["decision"] == "blocked"
    assert s["canonical"]["state"] != "PASS"


def test_control_log_tamper_fails_closed(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    events = _base_events(env, _claims(env))
    control = _write_control(tmp_path / "control.jsonl", events)
    raw = control.read_bytes().replace(b'"owner-alice"', b'"mallory"', 1)
    control.write_bytes(raw)
    subject_file = tmp_path / "subject.json"
    subject_file.write_text(json.dumps(env["subject"]), encoding="utf-8")
    report = g.check_guard(tmp_path, control, subject_file)
    assert report["guard_ok"] is False
    assert "CONTROL_CHAIN_INVALID" in _codes(report)
    assert report["slices"] == {}
    assert report["decision"] == "fail_closed"


def test_control_log_cannot_carry_verdict_fields(pass_data, tmp_path):
    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    claims = _claims(env)
    events = _base_events(env, claims)
    _add(events, "g06-freshness", "window.opened", {
        "window_id": "win-on10-1", "owner": "owner-alice",
        "authority_digest": env["authority_digest"], "anchor": env["prefix"],
        "subject": env["subject"],
        "consumers": [{"id": "ci", "mode": "canonical"}],
        "evidence": [{"kind": "cutover_approval", "ref": "owner://on10/approve"}],
        "state": "PASS",  # forbidden: only the evidence ledger may hold authoritative state
    })
    report = _run(env, events)
    assert report["guard_ok"] is False
    assert "CONTROL_FORBIDDEN_VERDICT_FIELD" in _codes(report)
    assert report["slices"]["g06-freshness"]["mode"] == "shadow"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def test_cli_exit_codes_and_json(pass_data, tmp_path):
    default = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--json"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120,
    )
    assert default.returncode == 0, default.stderr
    data = json.loads(default.stdout)
    assert data["schema"] == g.REPORT_SCHEMA
    assert data["guard_ok"] is True
    assert data["authority"] == "legacy_claim_only"

    env = _env(pass_data["store"], tmp_path, pass_data["subject"])
    events = _base_events(env, _claims(env))
    control = _write_control(tmp_path / "control.jsonl", events)
    raw = control.read_bytes().replace(b'"owner-alice"', b'"mallory"', 1)
    control.write_bytes(raw)
    subject_file = tmp_path / "subject.json"
    subject_file.write_text(json.dumps(env["subject"]), encoding="utf-8")
    bad = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--control", str(control),
         "--subject-file", str(subject_file), "--json"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120,
    )
    assert bad.returncode == 2, bad.stderr
    data2 = json.loads(bad.stdout)
    assert data2["guard_ok"] is False
    assert data2["decision"] == "fail_closed"
