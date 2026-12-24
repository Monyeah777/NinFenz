#!/usr/bin/env python3
"""ON-10 migration guard: read-only checks for the migration period.

Design record: results/app/WINDOWS_IADE_AUDIT-2026-12-21/
NF_ONTOLOGY_ON10_MIGRATION_GUARD-2026-12-24.md

The guard is a read-only diagnostic.  It never appends to an evidence ledger,
never rewrites the migration control log, never touches GATES / SELF_AUDIT /
baseline / the schedule, and does not decide whether a release is allowed.

It reads two things only when asked:
  * --control PATH   append-only "nf-on10-migration-control/1" JSONL switch log
  * --subject-file   optional freshly captured typed SubjectRef JSON

Without --control every legacy source remains F0 "legacy claim only"; no
canonical authority exists and no dual-source window can be open.  With a
control log the guard validates the state machine (legacy_claim -> shadow ->
cutover_open -> cutover_closed -> retired), the D1-D10 window invariants, the
frozen claim records, and recomputes the canonical state from the pinned
slice-local ON-06 ledger store (read-only).

Exit codes: 0 = no guard violation / canonical CONFLICT; 2 = violation or
canonical CONFLICT (fail-closed); 1 = unexpected guard failure.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Optional

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
import on06_slice as slice_mod  # noqa: E402  (sibling module in scripts/)

REPORT_SCHEMA = "nf-on10-guard-report/1"
CONTROL_SCHEMA = "nf-on10-migration-control/1"
CONTROL_ENTRY_DOMAIN = "nf-on10:control-entry/1"
CONTROL_LOG_DOMAIN = "nf-on10:control-log/1"
GENESIS = "sha256:" + ("0" * 64)

ENTRY_FIELDS = ("schema", "seq", "prev", "at", "by", "slice", "kind", "body", "entry_digest")
KINDS = (
    "slice.declared",
    "shadow.enabled",
    "window.opened",
    "consumer.switched",
    "window.closed",
    "slice.retired",
)
MODES = ("legacy_claim", "shadow", "cutover_open", "cutover_closed", "retired")
CANONICAL_MODES = ("shadow", "cutover_open", "cutover_closed", "retired")
CANONICAL_AUTHORITY_MODES = ("cutover_open", "cutover_closed", "retired")

CLAIM_TYPES = frozenset({
    "producer_self_report",
    "governance_disposition",
    "narrative_snapshot",
    "coordination_claim",
    "projection",
    "definition_candidate",
    "native_definition",
    "policy",
})
# Dispositions ON-09 section 5.1 / 5.3.
DISPOSITIONS = frozenset({
    "F0_claim",
    "F1_not_decision_input",
    "F2_archived_readonly",
    "permanently_noncanonical",
})
CLOSE_OK_DISPOSITIONS = frozenset({
    "F1_not_decision_input",
    "F2_archived_readonly",
    "permanently_noncanonical",
})
RETIRE_OK_DISPOSITIONS = frozenset({"F2_archived_readonly", "permanently_noncanonical"})
SUBJECT_RELATIONS = frozenset({"matches", "differs", "unknown"})
DECISION_STATES = frozenset({"PASS", "FAIL", "WARN", "ERROR", "UNKNOWN", "STALE", "CONFLICT"})
BLOCKING_STATES = frozenset({"FAIL", "WARN", "ERROR", "UNKNOWN", "STALE", "CONFLICT"})

# A control log is governance/switch state ONLY.  A verdict or canonical state
# written here would be a second truth source; these keys are forbidden outside
# legacy_claims[].raw_value (which is intentionally read-only legacy payload).
CONTROL_FORBIDDEN_KEYS = frozenset({
    "was", "state", "outcome", "verdict", "verdicts", "canonical_state",
    "eligibility", "eligibility_now", "gate_passed", "release_eligible",
    "passed", "failed", "status",
})
# Legacy JSON outputs must not acquire canonical authority fields.
LEGACY_FORBIDDEN_KEYS = frozenset({
    "was", "canonical_state", "adjudication_id", "adjudication_ids",
    "was_adjudication_id", "canonical_outcome",
})
LEGACY_JSON_SCAN_PATHS = (
    "app/results/GATES.json",
    "app/results/SELF_AUDIT.json",
    "protocol/verification_report.json",
    "protocol/conformance_report.json",
    "results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json",
    "results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json",
    "desktop/src/core/registry.json",
)

# Executable projection of the ON-09 frozen-claim registry.  It is a display
# classification, not a truth source and not an approved schema.  No entry can
# ever be promoted to was; the guard keeps canonical_state separate.
FROZEN_CLAIM_REGISTRY = (
    {
        "legacy_id": "legacy:gates:status",
        "source": "app/results/GATES.json",
        "pointer": "results[].status; dimensions[].status; head; self_audit; open_items",
        "claim_type": "producer_self_report",
        "disposition": "F0_claim",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "GATES self-report on an old head; 38 PASS / 2 FAIL and 38 etc. are claims, not was.",
    },
    {
        "legacy_id": "legacy:self_audit:summary",
        "source": "app/results/SELF_AUDIT.json",
        "pointer": "summary; dimensions[].status; head; open_items",
        "claim_type": "producer_self_report",
        "disposition": "F0_claim",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "covered/open/gap counts are self-report summary claims, not gate verdicts.",
    },
    {
        "legacy_id": "legacy:gates_definitions",
        "source": "app/gates/gates.json",
        "pointer": "QA0-QA8 checks; q0-schema-json appears twice with different rules",
        "claim_type": "definition_candidate",
        "disposition": "F0_claim",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Definition candidates only; QA families and blueprint G-xx tickets are not canonical Gate ids.",
    },
    {
        "legacy_id": "legacy:verify:summary",
        "source": "protocol/verification_report.json",
        "pointer": "summary; items[].status; declared; built_for_date",
        "claim_type": "producer_self_report",
        "disposition": "F0_claim",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Sample report, not all 57 checks and not linked to a current subject.",
    },
    {
        "legacy_id": "legacy:conformance:verdict",
        "source": "protocol/conformance_report.json",
        "pointer": "verdict; passed; total; contracts[].ok",
        "claim_type": "producer_self_report",
        "disposition": "F0_claim",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Another suite's report; cannot be merged with QA/verify.",
    },
    {
        "legacy_id": "legacy:risk:status",
        "source": "results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json",
        "pointer": "items[].status (fixed|accepted|open); head",
        "claim_type": "governance_disposition",
        "disposition": "F0_claim",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Governance disposition: accepted is not an exemption and fixed is not PASS.",
    },
    {
        "legacy_id": "legacy:blueprints:status",
        "source": "results/app/WINDOWS_IADE_AUDIT-2026-12-21/THREE_BLUEPRINT_CHECKLIST-2026-12-24.md",
        "pointer": "implemented / partial / missing; G-06 ticket; counts",
        "claim_type": "narrative_snapshot",
        "disposition": "permanently_noncanonical",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Dated narrative snapshot; never becomes a canonical object or verdict.",
    },
    {
        "legacy_id": "legacy:timeline:done",
        "source": "<DSH Timeline tree-89b8fc11482685fa / task status; not a repo object>",
        "pointer": "task.status = done (coordination only)",
        "claim_type": "coordination_claim",
        "disposition": "permanently_noncanonical",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Coordination word; no repo schema/export; must remain UNKNOWN subject_relation, never was.",
    },
    {
        "legacy_id": "legacy:audit:score",
        "source": "audit/ (historical 0.3.6 audit report: 100.0, partial, 32 not-run)",
        "pointer": "report score / status / partial dimension",
        "claim_type": "producer_self_report",
        "disposition": "permanently_noncanonical",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Historical audit snapshot for an old frozen scope; audit partial/100 is not current IADE was.",
    },
    {
        "legacy_id": "legacy:registry:mounted",
        "source": "desktop/src/core/registry.json",
        "pointer": "modules / mount_points / subscriptions / protocols; registered or mounted",
        "claim_type": "projection",
        "disposition": "F0_claim",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Registration projection; mounted/active registration is not canonical Unit lifecycle or PASS.",
    },
    {
        "legacy_id": "legacy:baseline:metrics",
        "source": "results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json",
        "pointer": "metrics.*; targets.*; head",
        "claim_type": "projection",
        "disposition": "F0_claim",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Ratchet baseline snapshot; never edited by migration and never a was.",
    },
    {
        "legacy_id": "legacy:docs:numbers",
        "source": "README.md; app/windows/README.md; docs/meta/VERSION-MATRIX.md; CHANGELOG.md",
        "pointer": "counts / versions / metrics in prose",
        "claim_type": "projection",
        "disposition": "permanently_noncanonical",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Display projection with a date/caliber; different version axes are not one release state.",
    },
    {
        "legacy_id": "legacy:release:manifests",
        "source": "results/app/RC_MANIFEST-2026-12-07.json; results/app/RELEASE_GATE-2026-12-07.json; results/app/RELEASE_ARTIFACTS-2026-12-21.json",
        "pointer": "ok / status / listed artifacts / manifest ids",
        "claim_type": "producer_self_report",
        "disposition": "F0_claim",
        "read_only": True, "producer_reported": True, "never_was": True,
        "note": "Candidate manifests and an old gate observation; no canonical Release exists without a named release owner + policy.",
    },
)


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _sha(value: Any) -> bool:
    return slice_mod.is_sha256(value)


def _sha_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _entry_digest(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "entry_digest"}
    return slice_mod.H(CONTROL_ENTRY_DOMAIN, slice_mod.canon(body))


def _log_digest(entries: list) -> str:
    return slice_mod.H(CONTROL_LOG_DOMAIN, slice_mod.canon({
        "schema": CONTROL_SCHEMA,
        "entry_digests": [e["entry_digest"] for e in entries],
    }))


class _Acc:
    def __init__(self) -> None:
        self.violations: list[dict] = []
        self.findings: list[dict] = []
        self.conflicts: list[dict] = []

    def violation(self, code: str, detail: str, slice_id: Optional[str] = None,
                  seq: Optional[int] = None) -> None:
        item = {"code": code, "detail": detail}
        if slice_id is not None:
            item["slice"] = slice_id
        if seq is not None:
            item["event_seq"] = seq
        self.violations.append(item)

    def finding(self, code: str, detail: str, slice_id: Optional[str] = None, **extra: Any) -> None:
        item = {"code": code, "detail": detail}
        if slice_id is not None:
            item["slice"] = slice_id
        item.update(extra)
        self.findings.append(item)

    def conflict(self, slice_id: str, view: dict, view_digest: Optional[str]) -> None:
        self.conflicts.append({
            "code": "CANONICAL_CONFLICT",
            "slice": slice_id,
            "reason_code": view.get("reason_code"),
            "view_digest": view_digest,
        })


# ---------------------------------------------------------------------------
# Static legacy-json scan: a legacy output must not smuggle canonical fields.
# ---------------------------------------------------------------------------
def _scan_legacy_json(root: Path, acc: _Acc) -> None:
    for rel in LEGACY_JSON_SCAN_PATHS:
        path = root / rel
        if not path.is_file():
            continue
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            acc.finding("LEGACY_JSON_UNPARSEABLE", f"{rel}: {exc}")
            continue

        def walk(value: Any, pointer: str) -> None:
            if isinstance(value, dict):
                for key, child in value.items():
                    child_ptr = f"{pointer}.{key}"
                    if key in LEGACY_FORBIDDEN_KEYS:
                        acc.violation(
                            "LEGACY_CONTAINS_CANONICAL_FIELD",
                            f"{rel}:{child_ptr} uses canonical authority key {key!r}; legacy fields must stay read-only claims",
                        )
                    walk(child, child_ptr)
            elif isinstance(value, list):
                for idx, child in enumerate(value):
                    walk(child, f"{pointer}[{idx}]")

        walk(obj, "$")


# ---------------------------------------------------------------------------
# Control log reading / canonical hash chain
# ---------------------------------------------------------------------------
def _read_control(path: Path, acc: _Acc) -> tuple[list[dict], bool]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        acc.violation("CONTROL_NOT_READABLE", f"cannot read control log: {exc}")
        return [], False
    if raw == b"":
        return [], True
    if not raw.endswith(b"\n"):
        acc.violation("CONTROL_CHAIN_INVALID", "control log has no trailing newline (torn tail is fail-closed)")
        return [], False
    lines = raw[:-1].split(b"\n")
    entries: list[dict] = []
    prev = GENESIS
    for index, line in enumerate(lines, start=1):
        if not line:
            acc.violation("CONTROL_CHAIN_INVALID", f"blank control line at seq {index}")
            return entries, False
        try:
            entry = json.loads(line.decode("utf-8"))
        except Exception as exc:
            acc.violation("CONTROL_CHAIN_INVALID", f"line {index} is not UTF-8 JSON: {exc}")
            return entries, False
        if not isinstance(entry, dict):
            acc.violation("CONTROL_CHAIN_INVALID", f"line {index} is not an object")
            return entries, False
        try:
            if slice_mod.canon(entry) != line:
                acc.violation("CONTROL_NOT_CANONICAL", f"line {index} is not canonical nf-canonical JSON bytes")
                return entries, False
        except Exception as exc:
            acc.violation("CONTROL_NOT_CANONICAL", f"line {index} cannot be canonicalized: {exc}")
            return entries, False
        for field in ENTRY_FIELDS:
            if field not in entry:
                acc.violation("CONTROL_CHAIN_INVALID", f"line {index} missing field {field!r}")
                return entries, False
        if entry.get("schema") != CONTROL_SCHEMA:
            acc.violation("CONTROL_CHAIN_INVALID", f"line {index}: bad schema {entry.get('schema')!r}")
            return entries, False
        if entry.get("seq") != index or isinstance(entry.get("seq"), bool):
            acc.violation("CONTROL_CHAIN_INVALID", f"line {index}: seq {entry.get('seq')!r} != {index}")
            return entries, False
        if entry.get("prev") != prev:
            acc.violation("CONTROL_CHAIN_INVALID", f"line {index}: prev does not equal prior entry_digest")
            return entries, False
        if not _nonempty(entry.get("at")) or not _nonempty(entry.get("by")) or not _nonempty(entry.get("slice")):
            acc.violation("CONTROL_CHAIN_INVALID", f"line {index}: at/by/slice must be non-empty strings")
            return entries, False
        if not isinstance(entry.get("body"), dict):
            acc.violation("CONTROL_CHAIN_INVALID", f"line {index}: body must be an object")
            return entries, False
        if entry.get("kind") not in KINDS:
            acc.violation("CONTROL_CHAIN_INVALID", f"line {index}: unknown kind {entry.get('kind')!r}")
            return entries, False
        recomputed = _entry_digest(entry)
        if entry.get("entry_digest") != recomputed:
            acc.violation("CONTROL_CHAIN_INVALID", f"line {index}: entry_digest mismatch")
            return entries, False
        entries.append(entry)
        prev = entry["entry_digest"]
    return entries, True


def _walk_control_keys(value: Any, pointer: str, hits: list[str]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if key in ("raw_value", "legacy_claims"):
                # raw_value is deliberately uncontrolled legacy payload; claims
                # are validated separately by _validate_claim.
                continue
            child_ptr = f"{pointer}.{key}"
            if key in CONTROL_FORBIDDEN_KEYS:
                hits.append(child_ptr)
            _walk_control_keys(child, child_ptr, hits)
    elif isinstance(value, list):
        for idx, child in enumerate(value):
            _walk_control_keys(child, f"{pointer}[{idx}]", hits)


# ---------------------------------------------------------------------------
# Claim validation (frozen read-only claim; never was)
# ---------------------------------------------------------------------------
def _validate_claim(claim: Any, root: Path, acc: _Acc, sid: str, seq: int) -> None:
    if not isinstance(claim, dict):
        acc.violation("CLAIM_FIELD_INVALID", "legacy claim must be an object", sid, seq)
        return
    if not _nonempty(claim.get("legacy_id")):
        acc.violation("CLAIM_FIELD_INVALID", "legacy_id required", sid, seq)
    source = claim.get("source")
    if not isinstance(source, dict) or not _nonempty(source.get("path")) or not _nonempty(source.get("pointer")):
        acc.violation("CLAIM_FIELD_INVALID", "source.path and source.pointer required", sid, seq)
    if claim.get("claim_type") not in CLAIM_TYPES:
        acc.violation("CLAIM_FIELD_INVALID", f"unknown claim_type {claim.get('claim_type')!r}", sid, seq)
    if claim.get("disposition") not in DISPOSITIONS:
        acc.violation("CLAIM_FIELD_INVALID", f"unknown disposition {claim.get('disposition')!r}", sid, seq)
    if claim.get("subject_relation") not in SUBJECT_RELATIONS:
        acc.violation("CLAIM_FIELD_INVALID", "subject_relation must be matches/differs/unknown", sid, seq)
    if not _nonempty(claim.get("owner")):
        acc.violation("CLAIM_FIELD_INVALID", "owner required", sid, seq)
    if not _nonempty(claim.get("captured_at")):
        acc.violation("CLAIM_FIELD_INVALID", "captured_at required", sid, seq)
    if claim.get("producer_reported") is not True:
        acc.violation("CLAIM_NOT_PRODUCER_REPORTED", "legacy claim must be producer_reported=true", sid, seq)
    if claim.get("read_only") is not True:
        acc.violation("CLAIM_NOT_READ_ONLY", "legacy claim must be read_only=true", sid, seq)
    if "was" in claim and claim.get("was") not in (None, False):
        acc.violation("CLAIM_UPGRADED_TO_WAS", "legacy claim carries was=truthy; was only comes from ledger adjudication", sid, seq)
    if "canonical_state" in claim and claim.get("canonical_state") not in ("UNKNOWN", "NOT_EVALUATED", None):
        acc.violation("CLAIM_UPGRADED_TO_WAS",
                      f"legacy claim canonical_state={claim.get('canonical_state')!r}; a claim cannot store a canonical verdict",
                      sid, seq)
    for key in ("outcome", "verdict", "eligibility", "eligibility_now", "gate_passed", "was_state"):
        if key in claim:
            acc.violation("CLAIM_UPGRADED_TO_WAS", f"legacy claim must not carry {key!r}; keep canonical state in a separate query", sid, seq)
    raw_sha = claim.get("raw_sha256")
    if raw_sha is not None and not _sha(raw_sha):
        acc.violation("CLAIM_FIELD_INVALID", "raw_sha256 must be sha256:<64 lowercase hex> or null", sid, seq)
    if isinstance(source, dict) and _nonempty(source.get("path")) and isinstance(source.get("path"), str):
        rel = source["path"]
        p = Path(rel)
        escaped = False
        if p.is_absolute() or ".." in p.parts:
            acc.violation("CLAIM_PATH_ESCAPE", f"legacy claim path must be root-relative: {rel!r}", sid, seq)
            escaped = True
        if not escaped:
            target = (root / p).resolve()
            try:
                target.relative_to(root.resolve())
            except ValueError:
                acc.violation("CLAIM_PATH_ESCAPE", f"legacy claim path escapes root: {rel!r}", sid, seq)
                escaped = True
            if not escaped:
                if target.is_file():
                    if raw_sha is None:
                        acc.violation("CLAIM_RAW_SHA_MISSING", f"{rel}: raw_sha256 required when the source exists", sid, seq)
                    elif raw_sha != _sha_file(target):
                        acc.finding("LEGACY_CLAIM_DRIFTED",
                                    f"{rel}: current bytes {_sha_file(target)} != captured {raw_sha}; claim stays read-only and is not was",
                                    sid, legacy_id=claim.get("legacy_id"), source=rel, expected=raw_sha,
                                    actual=_sha_file(target))
                else:
                    acc.finding("LEGACY_CLAIM_SOURCE_UNAVAILABLE",
                                f"{rel}: source not readable; claim cannot be rehashed and remains UNKNOWN evidence",
                                sid, legacy_id=claim.get("legacy_id"), source=rel)


# ---------------------------------------------------------------------------
# Ledger / view checks (read-only through on06_slice)
# ---------------------------------------------------------------------------
def _check_anchor(anchor: Any, entries: list[dict], acc: _Acc, sid: str, seq: int) -> bool:
    if not isinstance(anchor, dict):
        acc.violation("EVENT_FIELD_INVALID", "anchor object required", sid, seq)
        return False
    before = len(acc.violations)
    n = anchor.get("seq")
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        acc.violation("EVENT_FIELD_INVALID", f"anchor.seq invalid: {n!r}", sid, seq)
        return False
    if n > len(entries):
        acc.violation("LEDGER_PREFIX_ANCHOR_MISMATCH",
                      f"anchor.seq {n} exceeds current ledger seq {len(entries)} (truncated/rewritten ledger)",
                      sid, seq)
        return False
    pref = slice_mod.ledger_prefix(entries[:n])
    if anchor.get("head_digest") != pref["head_digest"] or anchor.get("ledger_digest") != pref["ledger_digest"]:
        acc.violation("LEDGER_PREFIX_ANCHOR_MISMATCH",
                      f"anchor seq={n} does not match immutable prefix head/ledger_digest", sid, seq)
        return False
    return len(acc.violations) == before


def _verify_ledger(st: dict, body: dict, control_dir: Path, acc: _Acc,
                   sid: str, seq: int) -> Optional[tuple[Any, list[dict], dict]]:
    if st.get("ledger_id") != slice_mod.LEDGER_ID:
        acc.violation("LEDGER_ADAPTER_UNAVAILABLE",
                      f"declared ledger_id {st.get('ledger_id')!r} is not the implemented slice-local {slice_mod.LEDGER_ID!r}",
                      sid, seq)
        return None
    rel = body.get("ledger_store") or st.get("store_path")
    if not _nonempty(rel):
        acc.violation("EVENT_FIELD_INVALID", "ledger_store path required", sid, seq)
        return None
    store_path = Path(rel)
    if not store_path.is_absolute():
        store_path = control_dir / store_path
    try:
        store = slice_mod.load_store(store_path)
    except Exception as exc:
        acc.violation("LEDGER_STORE_INVALID", f"{getattr(exc, 'code', type(exc).__name__)}: {exc}", sid, seq)
        return None
    try:
        entries = slice_mod.read_ledger(store)
    except Exception as exc:
        acc.violation("LEDGER_INVALID", f"{getattr(exc, 'code', type(exc).__name__)}: {exc}", sid, seq)
        return None
    if store.authority.get("ledger_id") != st.get("ledger_id"):
        acc.violation("LEDGER_ID_MISMATCH", f"store ledger_id {store.authority.get('ledger_id')!r} != declared {st.get('ledger_id')!r}", sid, seq)
        return None
    declared_auth = body.get("authority_digest") or st.get("authority_digest")
    if declared_auth != store.authority_digest:
        acc.violation("AUTHORITY_DIGEST_MISMATCH",
                      f"declared authority_digest {declared_auth!r} != store {store.authority_digest}", sid, seq)
    active = [g for g in store.authority.get("gates", []) if g.get("lifecycle") == "active"]
    active_refs = [{"id": g["definition"]["id"], "version": g["definition"]["version"],
                    "digest": g["definition_digest"]} for g in active]
    if st.get("gate_ref") not in active_refs:
        acc.violation("GATE_REF_MISMATCH",
                      f"declared gate_ref {st.get('gate_ref')!r} is not an active definition in the pinned store (active={active_refs})",
                      sid, seq)
    if len({ref["digest"] for ref in active_refs}) > 1:
        acc.violation("ACTIVE_DEFINITION_AMBIGUOUS", "store has multiple active definitions with different digests", sid, seq)
    _check_anchor(body.get("anchor"), entries, acc, sid, seq)
    return store, entries, slice_mod.ledger_prefix(entries)


def _derive(store: Any, subject: dict, acc: _Acc, sid: str, seq: Optional[int]) -> tuple[Optional[dict], Optional[str]]:
    try:
        view = slice_mod.derive_payload(store, subject)
        vd = slice_mod.view_digest(view)
        return view, vd
    except Exception as exc:
        acc.violation("DERIVE_FAILED", f"{type(exc).__name__}: {exc}", sid, seq)
        return None, None


def _check_basis(view: dict, acc: _Acc, sid: str, seq: Optional[int]) -> None:
    problems = []
    for key in ("gate_ref", "subject", "ledger_id", "prefix", "evidence_set_digest",
                "adjudication_ids", "reason_code", "eligibility_now", "state", "view"):
        if key == "view":
            continue
        if key not in view:
            problems.append(f"missing {key}")
    if not problems:
        gr = view.get("gate_ref")
        if not isinstance(gr, dict) or not _nonempty(gr.get("id")) or not isinstance(gr.get("version"), int) or not _sha(gr.get("digest")):
            problems.append("gate_ref lacks id/version/digest")
        pref = view.get("prefix")
        if not isinstance(pref, dict) or not isinstance(pref.get("seq"), int) or not _sha(pref.get("ledger_digest")) or not _sha(pref.get("head_digest")):
            problems.append("prefix lacks seq/head_digest/ledger_digest")
        if view.get("eligibility_now") != slice_mod.ELIGIBILITY.get(view.get("state")):
            problems.append("eligibility_now inconsistent with state")
    if problems:
        acc.violation("CANONICAL_BASIS_MISSING", "; ".join(problems), sid, seq)


def _summarize_view(view: dict, vd: Optional[str]) -> dict:
    out = {
        "state": view.get("state"),
        "eligibility_now": view.get("eligibility_now"),
        "reason_code": view.get("reason_code"),
        "view_digest": vd,
        "basis": {
            "gate_ref": view.get("gate_ref"),
            "subject": view.get("subject"),
            "ledger_id": view.get("ledger_id"),
            "prefix": view.get("prefix"),
            "evidence_set_digest": view.get("evidence_set_digest"),
            "adjudication_ids": view.get("adjudication_ids"),
            "run_ids": view.get("run_ids"),
            "reason_code": view.get("reason_code"),
        },
    }
    if "outcome" in view:
        out["outcome"] = view.get("outcome")
        out["native_verdict"] = view.get("native_verdict")
    if "prior_subject" in view:
        out["prior_subject"] = view.get("prior_subject")
    out["view"] = view
    return out


def _is_gate_ref(value: Any) -> bool:
    return (isinstance(value, dict) and _nonempty(value.get("id"))
            and isinstance(value.get("version"), int) and not isinstance(value.get("version"), bool)
            and value.get("version", 0) >= 1 and _sha(value.get("digest")))


def _subject(body: dict, acc: _Acc, sid: str, seq: int) -> Optional[dict]:
    try:
        return slice_mod.validate_subject_ref(body.get("subject"))
    except Exception as exc:
        acc.violation("SUBJECT_INVALID", f"{getattr(exc, 'code', type(exc).__name__)}: {exc}", sid, seq)
        return None


# ---------------------------------------------------------------------------
# Control event state machine
# ---------------------------------------------------------------------------
def _new_slice(sid: str) -> dict:
    return {
        "slice": sid,
        "mode": "legacy_claim",
        "gate_ref": None,
        "ledger_id": None,
        "owner": None,
        "legacy_claims": {},
        "legacy_order": [],
        "legacy_dispositions": {},
        "enable": None,
        "window": None,
        "retired": None,
        "store_path": None,
        "authority_digest": None,
    }


def _open_windows(ctx: dict) -> list[dict]:
    return [s for s in ctx["slices"].values() if s.get("window") and s["window"].get("open")]


def _claim_clone(claim: dict) -> dict:
    # only JSON-serializable, display-safe fields leave the guard
    keep = ("legacy_id", "source", "claim_type", "raw_value", "raw_claim", "legacy_head",
            "captured_at", "producer_reported", "read_only", "disposition", "subject_relation",
            "owner", "raw_sha256")
    return {k: claim.get(k) for k in keep if k in claim}


def _apply_events(entries: list[dict], root: Path, control_dir: Path, acc: _Acc) -> dict:
    ctx: dict = {"slices": {}, "stores": {}, "window_ids": set()}
    for entry in entries:
        seq = entry["seq"]
        sid = entry["slice"]
        kind = entry["kind"]
        body = entry["body"]
        before = len(acc.violations)
        hits: list[str] = []
        _walk_control_keys(entry, "$", hits)
        if hits:
            acc.violation("CONTROL_FORBIDDEN_VERDICT_FIELD",
                          f"{kind} at seq {seq} carries verdict/state keys {hits}; only the evidence ledger may hold authoritative state",
                          sid, seq)

        if kind == "slice.declared":
            if sid in ctx["slices"]:
                acc.violation("SLICE_REDECLARED", f"slice {sid!r} already declared", sid, seq)
                continue
            st = _new_slice(sid)
            if not _is_gate_ref(body.get("gate_ref")):
                acc.violation("EVENT_FIELD_INVALID", "gate_ref {id,version,digest} required", sid, seq)
            else:
                st["gate_ref"] = body.get("gate_ref")
            if not _nonempty(body.get("ledger_id")):
                acc.violation("EVENT_FIELD_INVALID", "ledger_id required", sid, seq)
            else:
                st["ledger_id"] = body.get("ledger_id")
            if not _nonempty(body.get("owner")):
                acc.violation("EVENT_FIELD_INVALID", "owner required", sid, seq)
            else:
                st["owner"] = body.get("owner")
            claims = body.get("legacy_claims")
            if not isinstance(claims, list) or not claims:
                acc.violation("EVENT_FIELD_INVALID", "legacy_claims must be a non-empty list", sid, seq)
                claims = []
            for claim in claims:
                _validate_claim(claim, root, acc, sid, seq)
                if isinstance(claim, dict) and _nonempty(claim.get("legacy_id")):
                    cid = claim["legacy_id"]
                    if cid in st["legacy_claims"]:
                        acc.violation("CLAIM_ID_DUPLICATE", f"legacy_id {cid!r} repeated", sid, seq)
                    else:
                        st["legacy_claims"][cid] = _claim_clone(claim)
                        st["legacy_order"].append(cid)
                        disp = claim.get("disposition")
                        st["legacy_dispositions"][cid] = disp if disp in DISPOSITIONS else None
            ctx["slices"][sid] = st
            continue

        st = ctx["slices"].get(sid)
        if st is None:
            acc.violation("SLICE_UNKNOWN", f"{kind} for undeclared slice {sid!r}", sid, seq)
            continue

        if kind == "shadow.enabled":
            if st["mode"] != "legacy_claim":
                acc.violation("TRANSITION_INVALID", f"shadow.enabled requires legacy_claim, current={st['mode']}", sid, seq)
                continue
            if not _nonempty(body.get("enablement_ref")):
                acc.violation("EVENT_FIELD_INVALID", "enablement_ref (named owner enablement record) required", sid, seq)
            if not _nonempty(body.get("owner")):
                acc.violation("EVENT_FIELD_INVALID", "owner required", sid, seq)
            if not _sha(body.get("authority_digest")):
                acc.violation("EVENT_FIELD_INVALID", "authority_digest sha256 required", sid, seq)
            subj = _subject(body, acc, sid, seq)
            anchor = body.get("anchor")
            if isinstance(anchor, dict) and isinstance(anchor.get("seq"), int) and anchor.get("seq") < 1:
                acc.violation("SHADOW_LEDGER_EMPTY", "shadow.enabled requires at least one accepted ledger entry (anchor.seq >= 1)", sid, seq)
            res = _verify_ledger(st, body, control_dir, acc, sid, seq)
            if res is not None and subj is not None:
                store, _entries, _prefix = res
                view, vd = _derive(store, subj, acc, sid, seq)
                if view is not None:
                    _check_basis(view, acc, sid, seq)
                    if view.get("state") == "CONFLICT":
                        acc.conflict(sid, view, vd)
            if len(acc.violations) != before or res is None or subj is None:
                continue
            store, _entries, _prefix = res
            st["mode"] = "shadow"
            st["store_path"] = body.get("ledger_store")
            st["authority_digest"] = body.get("authority_digest")
            st["enable"] = {"subject": subj, "anchor": body.get("anchor"),
                            "enablement_ref": body.get("enablement_ref")}
            ctx["stores"][sid] = store
            continue

        if kind == "window.opened":
            if st["mode"] != "shadow":
                acc.violation("TRANSITION_INVALID", f"window.opened requires shadow, current={st['mode']}", sid, seq)
                continue
            if _open_windows(ctx):
                acc.violation("MULTIPLE_ACTIVE_WINDOWS",
                              "at most one active dual-source window is allowed (D8); existing active window blocks this open",
                              sid, seq)
            wid = body.get("window_id")
            if not _nonempty(wid):
                acc.violation("EVENT_FIELD_INVALID", "window_id required", sid, seq)
            elif wid in ctx["window_ids"]:
                acc.violation("WINDOW_ID_REUSED", f"window_id {wid!r} was already used", sid, seq)
            if not _nonempty(body.get("owner")):
                acc.violation("EVENT_FIELD_INVALID", "owner required", sid, seq)
            if body.get("authority_digest") != st.get("authority_digest"):
                acc.violation("AUTHORITY_CHANGED_DURING_MIGRATION",
                              "authority_digest differs from shadow.enabled; a new definition needs a new gate version/digest and must not be swapped in silently (D10)",
                              sid, seq)
            subj = _subject(body, acc, sid, seq)
            ev = body.get("evidence")
            if not isinstance(ev, list) or not ev or not all(isinstance(x, dict) and _nonempty(x.get("kind")) and _nonempty(x.get("ref")) for x in ev):
                acc.violation("EVENT_FIELD_INVALID", "evidence [{kind,ref}] non-empty list required for window open", sid, seq)
            consumers = body.get("consumers")
            cm: dict[str, str] = {}
            if not isinstance(consumers, list) or not consumers:
                acc.violation("EVENT_FIELD_INVALID", "consumers non-empty list required", sid, seq)
                consumers = []
            for c in consumers:
                if not isinstance(c, dict) or not _nonempty(c.get("id")):
                    acc.violation("EVENT_FIELD_INVALID", "consumer needs id", sid, seq)
                    continue
                cid = c["id"]
                mode = c.get("mode")
                if cid in cm:
                    acc.violation("EVENT_FIELD_INVALID", f"duplicate consumer id {cid!r}", sid, seq)
                if mode not in ("canonical", "native_legacy"):
                    acc.violation("CONSUMER_MODE_INVALID",
                                  f"consumer {cid!r} mode={mode!r}; exactly one of canonical|native_legacy is allowed (D1/D3)",
                                  sid, seq)
                for key in ("fallback", "fallback_to", "legacy_fallback", "fallback_legacy"):
                    if c.get(key):
                        acc.violation("FALLBACK_DECLARED", f"consumer {cid!r} declares fallback {key!r} (D2 forbids legacy fallback)", sid, seq)
                for key in ("merge", "combine", "vote", "legacy_weight", "take_latest", "source_priority", "or"):
                    if c.get(key):
                        acc.violation("SOURCE_MERGE_DECLARED", f"consumer {cid!r} declares source merge {key!r} (D3 forbids OR/max/latest)", sid, seq)
                cm[cid] = mode
            if cm and not any(mode == "canonical" for mode in cm.values()):
                acc.violation("WINDOW_OPEN_REQUIRES_CANONICAL_CONSUMER",
                              "window starts when canonical is first used for a decision; at least one consumer must be canonical at open",
                              sid, seq)
            res = _verify_ledger(st, body, control_dir, acc, sid, seq)
            if res is not None and subj is not None:
                store, _entries, _prefix = res
                view, vd = _derive(store, subj, acc, sid, seq)
                if view is not None:
                    _check_basis(view, acc, sid, seq)
                    if view.get("state") == "CONFLICT":
                        acc.conflict(sid, view, vd)
            if len(acc.violations) != before or res is None or subj is None or not _nonempty(wid):
                continue
            st["mode"] = "cutover_open"
            st["window"] = {
                "window_id": wid,
                "open": True,
                "opened_seq": seq,
                "owner": body.get("owner"),
                "subject": subj,
                "anchor": body.get("anchor"),
                "consumers": cm,
                "evidence": ev,
                "closed": None,
            }
            ctx["window_ids"].add(wid)
            ctx["stores"][sid] = res[0]
            continue

        if kind == "consumer.switched":
            if st["mode"] != "cutover_open":
                acc.violation("TRANSITION_INVALID", f"consumer.switched requires cutover_open, current={st['mode']}", sid, seq)
                continue
            win = st["window"]
            if body.get("window_id") != win["window_id"]:
                acc.violation("WINDOW_ID_MISMATCH", "consumer.switched window_id does not match the open window", sid, seq)
                continue
            cid = body.get("consumer")
            to = body.get("to")
            if to != "canonical":
                if to in ("native_legacy", "legacy"):
                    acc.violation("CONSUMER_REVERT_FORBIDDEN", f"consumer {cid!r} cannot revert to legacy (D1)", sid, seq)
                else:
                    acc.violation("CONSUMER_MODE_INVALID", f"consumer.switched to={to!r}; only to=canonical is allowed", sid, seq)
                continue
            if cid not in win["consumers"]:
                acc.violation("CONSUMER_NOT_IN_MANIFEST", f"consumer {cid!r} is not on the cutover manifest; cannot be claimed switched", sid, seq)
                continue
            win["consumers"][cid] = "canonical"
            continue

        if kind == "window.closed":
            if st["mode"] != "cutover_open":
                acc.violation("TRANSITION_INVALID", f"window.closed requires cutover_open, current={st['mode']}", sid, seq)
                continue
            win = st["window"]
            if body.get("window_id") != win["window_id"]:
                acc.violation("WINDOW_ID_MISMATCH", "window.closed window_id does not match the open window", sid, seq)
            if not _nonempty(body.get("closed_by")):
                acc.violation("WINDOW_CLOSE_OWNER_MISSING", "named closed_by owner required to close the window", sid, seq)
            remaining = sorted(cid for cid, mode in win["consumers"].items() if mode != "canonical")
            if remaining:
                acc.violation("WINDOW_CLOSE_CONSUMERS_NOT_CANONICAL",
                              f"all manifest consumers must be canonical-only at close (D1); still native_legacy: {remaining}",
                              sid, seq)
            ev = body.get("evidence")
            proof_kinds = {"test", "code_scan", "ci"}
            ev_ok = (isinstance(ev, list) and bool(ev)
                     and all(isinstance(x, dict) and _nonempty(x.get("kind")) and _nonempty(x.get("ref")) for x in ev))
            if not ev_ok or not any(x.get("kind") in proof_kinds for x in ev):
                acc.violation("WINDOW_CLOSE_EVIDENCE_MISSING",
                              "close needs evidence [{kind,ref}] incl. at least one test|code_scan|ci proof (D1/D8)", sid, seq)
            disp = body.get("legacy_dispositions")
            if not isinstance(disp, dict):
                disp = {}
            for cid in st["legacy_order"]:
                val = disp.get(cid)
                if val is None or val not in CLOSE_OK_DISPOSITIONS:
                    acc.violation("WINDOW_CLOSE_LEGACY_DISPOSITION_MISSING",
                                  f"legacy claim {cid!r} must be downgraded to F1/F2/permanently_noncanonical at close; got {val!r}",
                                  sid, seq)
            for cid in disp:
                if cid not in st["legacy_claims"]:
                    acc.violation("LEGACY_DISPOSITION_UNKNOWN", f"legacy_dispositions names unknown claim {cid!r}", sid, seq)
            res = _verify_ledger(st, body, control_dir, acc, sid, seq)
            view = None
            vd = None
            if res is not None:
                view, vd = _derive(res[0], win["subject"], acc, sid, seq)
                if view is not None:
                    _check_basis(view, acc, sid, seq)
                    if view.get("state") == "CONFLICT":
                        acc.conflict(sid, view, vd)
                    if view.get("state") not in ("PASS", "FAIL", "WARN", "ERROR"):
                        acc.violation("WINDOW_CLOSE_CANONICAL_NOT_DECIDABLE",
                                      f"canonical state {view.get('state')} ({view.get('reason_code')}) cannot close a window; only a determinate adjudicated state may (UNKNOWN/CONFLICT/STALE block)",
                                      sid, seq)
            if len(acc.violations) != before or res is None:
                continue
            st["mode"] = "cutover_closed"
            win["open"] = False
            win["closed"] = {"seq": seq, "closed_by": body.get("closed_by"), "evidence": ev,
                             "anchor": body.get("anchor"), "view_digest": vd}
            st["legacy_dispositions"] = {cid: disp.get(cid) for cid in st["legacy_order"]}
            ctx["stores"][sid] = res[0]
            continue

        if kind == "slice.retired":
            if st["mode"] != "cutover_closed":
                acc.violation("RETIRE_REQUIRES_CLOSED_WINDOW",
                              f"slice.retired requires cutover_closed (window closed), current={st['mode']}", sid, seq)
                continue
            if not _nonempty(body.get("owner")):
                acc.violation("EVENT_FIELD_INVALID", "owner required for retire", sid, seq)
            if not body.get("archive_ref"):
                acc.violation("EVENT_FIELD_INVALID", "archive_ref required for retire (F2 archive read-only)", sid, seq)
            disp = body.get("legacy_dispositions")
            if not isinstance(disp, dict):
                disp = {}
            for cid in st["legacy_order"]:
                val = disp.get(cid)
                if val not in RETIRE_OK_DISPOSITIONS:
                    acc.violation("RETIRE_REQUIRES_F2",
                                  f"retire requires F2_archived_readonly or permanently_noncanonical for {cid!r}; got {val!r}",
                                  sid, seq)
            for cid in disp:
                if cid not in st["legacy_claims"]:
                    acc.violation("LEGACY_DISPOSITION_UNKNOWN", f"legacy_dispositions names unknown claim {cid!r}", sid, seq)
            res = _verify_ledger(st, body, control_dir, acc, sid, seq)
            if res is not None:
                view, vd = _derive(res[0], st["window"]["subject"], acc, sid, seq)
                if view is not None:
                    _check_basis(view, acc, sid, seq)
                    if view.get("state") == "CONFLICT":
                        acc.conflict(sid, view, vd)
            if len(acc.violations) != before or res is None:
                continue
            st["mode"] = "retired"
            st["retired"] = {"seq": seq, "owner": body.get("owner"), "archive_ref": body.get("archive_ref"),
                             "anchor": body.get("anchor")}
            st["legacy_dispositions"] = {cid: disp.get(cid) for cid in st["legacy_order"]}
            ctx["stores"][sid] = res[0]
            continue

    return ctx


# ---------------------------------------------------------------------------
# Final read-only query and report assembly
# ---------------------------------------------------------------------------
def _legacy_hint(raw: Any) -> Optional[str]:
    if isinstance(raw, str):
        word = raw.strip().upper()
        if word in ("PASS", "FAIL", "WARN", "ERROR"):
            return word
        return None
    if isinstance(raw, dict):
        for key in ("status", "state", "verdict", "outcome"):
            val = raw.get(key)
            if isinstance(val, str):
                word = val.strip().upper()
                if word in ("PASS", "FAIL", "WARN", "ERROR"):
                    return word
    return None


def _read_subject_file(path: Path, acc: _Acc) -> Optional[dict]:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return slice_mod.validate_subject_ref(obj)
    except Exception as exc:
        acc.violation("SUBJECT_FILE_INVALID", f"{path}: {getattr(exc, 'code', type(exc).__name__)}: {exc}")
        return None


def check_guard(root: Any, control_path: Any = None, subject_file: Any = None) -> dict:
    root = Path(root).resolve()
    acc = _Acc()
    _scan_legacy_json(root, acc)

    control = Path(control_path).resolve() if control_path else None
    control_present = control is not None and control.is_file()
    control_dir = control.parent if control is not None else root
    entries: list[dict] = []
    control_valid = True
    if control is not None:
        if not control_present:
            acc.violation("CONTROL_NOT_READABLE", f"control log not found: {control}")
            control_valid = False
        else:
            entries, control_valid = _read_control(control, acc)
    else:
        acc.finding("NO_CONTROL_RECORD",
                    "no migration control log supplied; all legacy sources remain F0 legacy-claim only, no canonical authority, no window")

    if not control_valid:
        ctx = {"slices": {}, "window_ids": set()}
        entries_for_report = entries
    else:
        ctx = _apply_events(entries, root, control_dir, acc)
        entries_for_report = entries

    subject_override: Optional[dict] = None
    if subject_file:
        subject_override = _read_subject_file(Path(subject_file), acc)

    any_ledger = any(st["mode"] in CANONICAL_MODES for st in ctx["slices"].values())
    recaptured: Optional[dict] = None
    recapture_error: Optional[str] = None
    if any_ledger and subject_override is None:
        try:
            cap = slice_mod.capture_root_inputs(root)
            recaptured, _manifest = slice_mod.subject_from_inputs(cap["head"], cap["files"])
        except Exception as exc:
            recapture_error = f"{getattr(exc, 'code', type(exc).__name__)}: {exc}"

    slice_outputs: dict[str, dict] = {}
    for sid in sorted(ctx["slices"]):
        st = ctx["slices"][sid]
        mode = st["mode"]
        declared_subject = None
        if st.get("window"):
            declared_subject = st["window"].get("subject")
        elif st.get("enable"):
            declared_subject = st["enable"].get("subject")
        query_subject = None
        subject_source = "none"
        subject_current: Optional[bool] = None
        if declared_subject is not None:
            if subject_override is not None:
                query_subject, subject_source = subject_override, "subject_file"
                subject_current = (query_subject == declared_subject)
            elif recaptured is not None:
                query_subject, subject_source = recaptured, "recaptured_root"
                subject_current = (query_subject == declared_subject)
            else:
                query_subject, subject_source = declared_subject, "declared"
                subject_current = None
                acc.finding("SUBJECT_RECAPTURE_UNAVAILABLE",
                            f"cannot recapture the current subject ({recapture_error}); decision is fail-closed until a current subject is supplied",
                            sid)

        canonical = None
        decision = "no_canonical_authority"
        if mode in CANONICAL_MODES and query_subject is not None:
            store = ctx["stores"].get(sid)
            if store is None:
                acc.violation("LEDGER_STORE_MISSING", "no verified store for a canonical-mode slice", sid)
            else:
                view, vd = _derive(store, query_subject, acc, sid, None)
                if view is not None:
                    _check_basis(view, acc, sid, None)
                    if view.get("state") == "CONFLICT":
                        acc.conflict(sid, view, vd)
                    canonical = _summarize_view(view, vd)
                    canonical["query_subject"] = query_subject
                    canonical["subject_source"] = subject_source
                    canonical["subject_matches_declared"] = subject_current
                    if mode == "shadow":
                        decision = "shadow_display_only"
                    elif view.get("state") == "PASS" and subject_current is True:
                        decision = "canonical_pass"
                    elif subject_current is not True:
                        decision = "blocked"
                        canonical["decision_reason"] = "CURRENT_SUBJECT_NOT_VERIFIED" if subject_current is None else "SUBJECT_CHANGED"
                    else:
                        decision = "blocked"

        legacy_view = []
        canonical_state = canonical.get("state") if canonical else None
        for cid in st["legacy_order"]:
            claim = st["legacy_claims"][cid]
            raw = claim.get("raw_value", claim.get("raw_claim"))
            hint = _legacy_hint(raw)
            relation = "not_comparable"
            shown_state = canonical_state or "UNKNOWN"
            if hint is not None:
                if canonical_state is None:
                    relation = "no_canonical_authority"
                elif hint == canonical_state:
                    relation = "matches"
                else:
                    relation = "differs"
                    acc.finding("LEGACY_CANONICAL_DIVERGENCE",
                                f"legacy claim {cid!r} raw={hint} vs canonical {canonical_state}; canonical governs, legacy stays a read-only finding",
                                sid, legacy_id=cid, legacy_value=hint, canonical_state=canonical_state)
            legacy_view.append({
                "legacy_id": cid,
                "source": claim.get("source"),
                "claim_type": claim.get("claim_type"),
                "raw_value": raw,
                "legacy_head": claim.get("legacy_head"),
                "captured_at": claim.get("captured_at"),
                "producer_reported": True,
                "read_only": True,
                "disposition": st["legacy_dispositions"].get(cid),
                "subject_relation": claim.get("subject_relation"),
                "canonical_state": shown_state,
                "legacy_vs_canonical": relation,
            })

        decision_authority = ("canonical_ledger" if mode in CANONICAL_AUTHORITY_MODES
                              else "shadow_only" if mode == "shadow" else "none")
        out = {
            "slice": sid,
            "mode": mode,
            "decision_authority": decision_authority,
            "decision": decision,
            "owner": st.get("owner"),
            "gate_ref": st.get("gate_ref"),
            "ledger_id": st.get("ledger_id"),
            "store_path": st.get("store_path"),
            "authority_digest": st.get("authority_digest"),
            "legacy_claims": legacy_view,
            "legacy_dispositions": dict(st["legacy_dispositions"]),
            "window": st.get("window"),
            "retired": st.get("retired"),
            "canonical": canonical,
        }
        slice_outputs[sid] = out

    active_windows = []
    for sid, st in ctx["slices"].items():
        win = st.get("window")
        if win and win.get("open"):
            active_windows.append({
                "slice": sid, "window_id": win.get("window_id"),
                "consumers": dict(win.get("consumers", {})),
                "opened_seq": win.get("opened_seq"),
            })
    modes = [st["mode"] for st in ctx["slices"].values()]
    if not modes or all(m == "legacy_claim" for m in modes):
        authority = "legacy_claim_only"
    elif any(m in CANONICAL_AUTHORITY_MODES for m in modes) and all(m in CANONICAL_AUTHORITY_MODES for m in modes):
        authority = "canonical_ledger"
    elif any(m in CANONICAL_AUTHORITY_MODES for m in modes):
        authority = "mixed"
    elif any(m == "shadow" for m in modes):
        authority = "shadow_only"
    else:
        authority = "legacy_claim_only"

    guard_ok = not acc.violations and not acc.conflicts
    canonical_slices = [o for o in slice_outputs.values() if o["decision_authority"] == "canonical_ledger"]
    if not guard_ok:
        decision = "fail_closed"
    elif not canonical_slices:
        decision = "no_canonical_authority"
    elif any(o["decision"] != "canonical_pass" for o in canonical_slices):
        decision = "blocked"
    else:
        decision = "canonical_pass_only"

    report = {
        "schema": REPORT_SCHEMA,
        "read_only": True,
        "guard_ok": guard_ok,
        "decision": decision,
        "canonical_authority_present": bool(canonical_slices),
        "authority": authority,
        "root": str(root),
        "control": {
            "path": str(control) if control is not None else None,
            "present": control_present,
            "schema": CONTROL_SCHEMA,
            "entries": len(entries_for_report),
            "control_digest": _log_digest(entries_for_report) if entries_for_report else None,
        },
        "active_windows": active_windows,
        "migration_complete": bool(slice_outputs) and guard_ok and all(o["mode"] == "retired" for o in slice_outputs.values()),
        "slices": slice_outputs,
        "frozen_claim_registry": [dict(x) for x in FROZEN_CLAIM_REGISTRY],
        "legacy_findings": acc.findings,
        "violations": acc.violations,
        "conflicts": acc.conflicts,
    }
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="on10_migration_guard.py",
        description="ON-10 read-only migration guard: legacy claim freeze, single-source switch state, dual-source window D1-D10 checks.",
    )
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]),
                        help="repository root (default: parent of scripts/)")
    parser.add_argument("--control", default=None,
                        help="optional nf-on10-migration-control/1 JSONL switch log (read-only)")
    parser.add_argument("--subject-file", default=None,
                        help="optional freshly captured SubjectRef JSON used as the current query subject")
    parser.add_argument("--json", action="store_true", help="emit JSON (the only supported output)")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = check_guard(args.root, args.control, args.subject_file)
    except Exception as exc:  # defensive: never report success on an internal error
        print(json.dumps({"schema": REPORT_SCHEMA, "read_only": True, "guard_ok": False,
                          "decision": "fail_closed", "error": f"{type(exc).__name__}: {exc}"},
                         ensure_ascii=False, indent=2, sort_keys=True))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["guard_ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
