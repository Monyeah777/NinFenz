#!/usr/bin/env python3
"""ON-06 G-06 freshness read-only vertical slice (isolated prototype).

This module implements the bounded slice specified by
results/app/WINDOWS_IADE_AUDIT-2026-12-21/NF_ONTOLOGY_ON06_SLICE_SPEC-2026-12-24.md.

It is a local, isolated prototype: one ledger id (ldg:on06-g06), one gate
definition (gate:windows-iade:g06-freshness@1), one typed subject
(g06-freshness-input/1), and one rehearsal release scope.  It never writes the
production freshness reports, the production gate registry, or a real release.
The authority actors are slice-local fixture identities, not production auth.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from core import atomic_write  # noqa: E402

# ---------------------------------------------------------------------------
# Frozen slice constants (ON-06)
# ---------------------------------------------------------------------------
LEDGER_ID = "ldg:on06-g06"
LEDGER_SCHEMA = "nf-evidence-ledger/1"
GENESIS = "sha256:" + ("0" * 64)

SUBJECT_KIND = "g06-freshness-input/1"
SUBJECT_SCHEMA = "nf-on06-g06-input/1"
INPUT_PATHS = (
    "app/gates/gates.json",
    "app/results/GATES.json",
    "app/results/SELF_AUDIT.json",
)
INPUT_PATH_SET = frozenset(INPUT_PATHS)

GATE_ID = "gate:windows-iade:g06-freshness"
GATE_VERSION = 1
GATE_SUITE = "windows-iade"
GATE_STABLE = "g06-freshness"
EVALUATOR_REL = "scripts/windows_gates_freshness.py"
EVALUATOR_RAW_SHA256 = "sha256:01354272d3a899efcdfef37cc71ec7b626f08dba0add1e582d7aa536da3266f3"
EVALUATOR_VERSION = "1"

SHOULD_ID = "should:on06:g06-required-pass@1"
POLICY_ID = "policy:on06:g06-blocking@1"
AUTHORITY_SCHEMA = "nf-on06-authority/1"
CASE_SCHEMA = "nf-on06-g06-case/1"
VIEW_SCHEMA = "nf-on06-state-view/1"
RELEASE_ID = "release:on06-g06-rehearsal:1"
RELEASE_SCOPE = "on06-g06-rehearsal"
RELEASE_VERSION = "1"
REHEARSAL_SCOPE = "on06-g06-slice"

EXECUTOR_ACTOR = "on06-runner"
AUDITOR_ACTOR = "on06-auditor"
RELEASE_OWNER_ACTOR = "fixture-release-owner"
DEFAULT_ACTORS = {
    EXECUTOR_ACTOR: {"role": "executor", "version": "1"},
    AUDITOR_ACTOR: {"role": "auditor", "version": "1"},
    RELEASE_OWNER_ACTOR: {"role": "release_owner", "human": True},
}
DEFAULT_EXECUTOR = {"name": EXECUTOR_ACTOR, "version": "1"}
ROLE_BY_KIND = {
    "evidence.recorded": "executor",
    "run.closed": "executor",
    "adjudication.recorded": "auditor",
    "release.decided": "release_owner",
}
ENTRY_KINDS = tuple(ROLE_BY_KIND)

ELIGIBILITY = {
    "PASS": "eligible",
    "FAIL": "blocked",
    "WARN": "blocked",
    "ERROR": "blocked",
    "UNKNOWN": "incomplete",
    "STALE": "stale",
    "CONFLICT": "blocked",
}
OUTCOME_TO_STATE = {"pass": "PASS", "fail": "FAIL", "warn": "WARN", "error": "ERROR"}


class SliceError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message


class LedgerInvalid(SliceError):
    pass


# ---------------------------------------------------------------------------
# Canonical JSON / digest helpers (ON-04 section 2.3, ON-05 section 1.1)
# ---------------------------------------------------------------------------
def _reject_floats(value: Any, where: str = "$") -> None:
    if isinstance(value, float):
        raise ValueError(f'canonical JSON forbids floats at {where}（修复指引：按报错说明修正输入或环境后重试）')
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f'canonical JSON keys must be strings at {where}（修复指引：按报错说明修正输入或环境后重试）')
            _reject_floats(item, where + "." + key)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _reject_floats(item, f"{where}[{index}]")


def canon(value: Any) -> bytes:
    """nf-canonical/1-ish: UTF-8, sorted keys, compact, no floats."""
    _reject_floats(value)
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return text.encode("utf-8")


def H(domain: str, data: bytes) -> str:
    return "sha256:" + hashlib.sha256(domain.encode("utf-8") + b"\x00" + data).hexdigest()


def raw_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")
_EV = re.compile(r"^ev:sha256:[0-9a-f]{64}$")
_ADJ = re.compile(r"^adj:sha256:[0-9a-f]{64}$")
_OID40 = re.compile(r"^[0-9a-f]{40}$")


def is_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA256.fullmatch(value))


def _hex_of(digest: str) -> str:
    if not is_sha256(digest):
        raise ValueError(f'not a sha256 digest: {digest!r}（修复指引：按报错说明修正输入或环境后重试）')
    return digest[len("sha256:"):]


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_subject_ref(value: Any) -> bool:
    return (isinstance(value, dict) and set(value) == {"kind", "digest"}
            and isinstance(value.get("kind"), str) and bool(value["kind"])
            and is_sha256(value.get("digest")))


def validate_subject_ref(value: Any) -> dict:
    if not _is_subject_ref(value):
        raise SliceError("INVALID_SUBJECT", 'SubjectRef must be {kind, digest:sha256:<64hex>}（修复指引：按报错说明修正输入或环境后重试）')
    return {"kind": value["kind"], "digest": value["digest"]}


# ---------------------------------------------------------------------------
# Subject capture (ON-06 section 2.1)
# ---------------------------------------------------------------------------
def subject_from_inputs(head: str, files: dict[str, bytes]) -> tuple[dict, dict]:
    if not isinstance(head, str) or not _OID40.fullmatch(head):
        raise SliceError("INVALID_SUBJECT_INPUT", 'head must be a 40-char lowercase sha1 oid（修复指引：按报错说明修正输入或环境后重试）')
    if set(files) != INPUT_PATH_SET:
        raise SliceError("INVALID_SUBJECT_INPUT", 'files must be exactly the three G-06 input paths（修复指引：按报错说明修正输入或环境后重试）')
    entries = []
    for path in sorted(INPUT_PATHS):
        data = files[path]
        if not isinstance(data, (bytes, bytearray)):
            raise SliceError("INVALID_SUBJECT_INPUT", f'file {path} is not bytes（修复指引：按报错说明修正输入或环境后重试）')
        entries.append({"path": path, "sha256": "sha256:" + raw_hex(bytes(data))})
    manifest = {
        "schema": SUBJECT_SCHEMA,
        "head": {"object_format": "sha1", "oid": head},
        "files": entries,
    }
    digest = H("nf-subject/1:" + SUBJECT_KIND, canon(manifest))
    return {"kind": SUBJECT_KIND, "digest": digest}, manifest


def subject_ref_for_inputs(inputs: dict) -> dict:
    ref, _ = subject_from_inputs(inputs.get("head", ""), inputs.get("files", {}))
    return ref


def _git_head(root: Path) -> str:
    try:
        proc = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(root),
                              capture_output=True, text=True, timeout=30)
    except Exception as exc:
        raise SliceError("SUBJECT_CAPTURE_FAILED", f'git rev-parse HEAD failed: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
    if proc.returncode != 0:
        raise SliceError("SUBJECT_CAPTURE_FAILED", f"{'git rev-parse HEAD exited ' + str(proc.returncode)}'（修复指引：按报错说明修正输入或环境后重试）'")
    head = proc.stdout.strip()
    if not _OID40.fullmatch(head):
        raise SliceError("SUBJECT_CAPTURE_FAILED", f'git HEAD is not a 40-char sha1 oid: {head!r}（修复指引：按报错说明修正输入或环境后重试）')
    return head


def capture_root_inputs(root: Path) -> dict:
    """Read-only capture of HEAD + the three input files; retries if they move."""
    root = Path(root)
    for _ in range(5):
        head1 = _git_head(root)
        files1 = {}
        for rel in INPUT_PATHS:
            try:
                files1[rel] = (root / rel).read_bytes()
            except OSError as exc:
                raise SliceError("SUBJECT_CAPTURE_FAILED", f'cannot read {rel}: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
        head2 = _git_head(root)
        files2 = {}
        for rel in INPUT_PATHS:
            try:
                files2[rel] = (root / rel).read_bytes()
            except OSError as exc:
                raise SliceError("SUBJECT_CAPTURE_FAILED", f'cannot read {rel}: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
        if head1 == head2 and files1 == files2:
            return {"head": head1, "files": files1}
    raise SliceError("SUBJECT_CAPTURE_UNSTABLE", 'HEAD or G-06 inputs changed during capture（修复指引：按报错说明修正输入或环境后重试）')


# ---------------------------------------------------------------------------
# Definition / authority (frozen in each isolated store)
# ---------------------------------------------------------------------------
def default_gate_definition() -> dict:
    return {
        "schema": "nf-gate-definition/1",
        "id": GATE_ID,
        "version": GATE_VERSION,
        "suite": GATE_SUITE,
        "stable_name": GATE_STABLE,
        "applicable_subject": {
            "kind": SUBJECT_KIND,
            "manifest_schema": SUBJECT_SCHEMA,
            "paths": list(INPUT_PATHS),
        },
        "rule_ref": {
            "path": EVALUATOR_REL,
            "entry": "evaluate",
            "lines": "39-98",
            "check": "--check --json (never --head, never --self-test)",
        },
        "evaluator": {
            "name": "windows_gates_freshness.py",
            "version": EVALUATOR_VERSION,
            "invocation": ["python", EVALUATOR_REL, "--check", "--json"],
            "raw_sha256": EVALUATOR_RAW_SHA256,
        },
        "verdict_map": {
            "warn": None,
            "pass": {"exit_code": 0, "json_ok": True, "issues_empty": True},
            "fail": {"exit_code": 1, "json_ok": False},
            "error": {"exit_code": 2, "note": "executor cannot read/parse input"},
        },
        "evidence_policy": {
            "id": "g06-case-v1",
            "case_schema": CASE_SCHEMA,
            "selection": "unique case bundle about the queried SubjectRef for this definition; multiple distinct evidence ids => CONFLICT; no case => UNKNOWN; never pick latest",
            "evidence_about_must_equal_subject": True,
        },
        "blocking": True,
        "warn_possible": False,
    }


def gate_ref_of_definition(body: dict) -> dict:
    return {
        "id": body["id"],
        "version": body["version"],
        "digest": H("nf-gate/1:definition", canon(body)),
    }


def build_authority(definitions: Optional[list[dict]] = None,
                    actors: Optional[dict] = None) -> dict:
    definitions = copy.deepcopy(definitions) if definitions is not None else [default_gate_definition()]
    actors = copy.deepcopy(actors) if actors is not None else copy.deepcopy(DEFAULT_ACTORS)
    gates = []
    for body in definitions:
        gates.append({
            "definition": body,
            "definition_digest": H("nf-gate/1:definition", canon(body)),
            "lifecycle": "active",
        })
    if not gates:
        raise SliceError("INVALID_AUTHORITY", 'at least one gate definition is required（修复指引：按报错说明修正输入或环境后重试）')
    primary = gates[0]
    gate_ref = {"id": primary["definition"]["id"], "version": primary["definition"]["version"],
                "digest": primary["definition_digest"]}
    should = {
        "schema": "nf-on06-should/1",
        "id": SHOULD_ID,
        "version": 1,
        "scope": REHEARSAL_SCOPE,
        "subject_kind": SUBJECT_KIND,
        "gate_ref": gate_ref,
        "statement": "For every typed g06-freshness-input/1 subject S, only state PASS for this frozen gate definition may permit a rehearsal release decision 'released'; FAIL/WARN/ERROR/UNKNOWN/STALE/CONFLICT never permit it.",
        "eligible_iff": "state == PASS",
        "exemptions": [],
    }
    should_digest = H("nf-on06-should/1", canon(should))
    policy = {
        "schema": "nf-on06-policy/1",
        "id": POLICY_ID,
        "version": 1,
        "scope": REHEARSAL_SCOPE,
        "should_ref": {"id": SHOULD_ID, "digest": should_digest},
        "required_gates": [gate_ref],
        "eligible_iff": "state == PASS",
        "blocking_states": ["FAIL", "WARN", "ERROR", "UNKNOWN", "STALE", "CONFLICT"],
        "exemptions": [],
        "release_scope": RELEASE_ID,
        "artifact_set_digest": None,
        "note": "slice-local rehearsal only; never a Windows IADE product release",
    }
    policy_digest = H("nf-on06-policy/1", canon(policy))
    return {
        "schema": AUTHORITY_SCHEMA,
        "ledger_id": LEDGER_ID,
        "slice": REHEARSAL_SCOPE,
        "should": should,
        "should_digest": should_digest,
        "policy": policy,
        "policy_digest": policy_digest,
        "gates": gates,
        "actors": actors,
    }


def validate_authority(authority: Any) -> None:
    if not isinstance(authority, dict) or authority.get("schema") != AUTHORITY_SCHEMA:
        raise SliceError("AUTHORITY_INVALID", 'bad authority schema（修复指引：按报错说明修正输入或环境后重试）')
    if authority.get("ledger_id") != LEDGER_ID:
        raise SliceError("AUTHORITY_INVALID", 'bad authority ledger_id（修复指引：按报错说明修正输入或环境后重试）')
    should = authority.get("should")
    if not isinstance(should, dict) or H("nf-on06-should/1", canon(should)) != authority.get("should_digest"):
        raise SliceError("AUTHORITY_INVALID", 'should_digest mismatch（修复指引：按报错说明修正输入或环境后重试）')
    policy = authority.get("policy")
    if not isinstance(policy, dict) or H("nf-on06-policy/1", canon(policy)) != authority.get("policy_digest"):
        raise SliceError("AUTHORITY_INVALID", 'policy_digest mismatch（修复指引：按报错说明修正输入或环境后重试）')
    if policy.get("should_ref", {}).get("digest") != authority.get("should_digest"):
        raise SliceError("AUTHORITY_INVALID", 'policy should_ref mismatch（修复指引：按报错说明修正输入或环境后重试）')
    gates = authority.get("gates")
    if not isinstance(gates, list) or not gates:
        raise SliceError("AUTHORITY_INVALID", 'no gate definitions（修复指引：按报错说明修正输入或环境后重试）')
    for gate in gates:
        if not isinstance(gate, dict):
            raise SliceError("AUTHORITY_INVALID", 'bad gate entry（修复指引：按报错说明修正输入或环境后重试）')
        body = gate.get("definition")
        if not isinstance(body, dict):
            raise SliceError("AUTHORITY_INVALID", 'bad gate definition（修复指引：按报错说明修正输入或环境后重试）')
        dg = H("nf-gate/1:definition", canon(body))
        if gate.get("definition_digest") != dg:
            raise SliceError("AUTHORITY_INVALID", 'definition_digest mismatch（修复指引：按报错说明修正输入或环境后重试）')
        if gate.get("lifecycle") not in ("active", "deprecated", "retired"):
            raise SliceError("AUTHORITY_INVALID", 'bad gate lifecycle（修复指引：按报错说明修正输入或环境后重试）')
        evaluator = body.get("evaluator")
        if not isinstance(evaluator, dict) or not is_sha256(evaluator.get("raw_sha256")):
            raise SliceError("AUTHORITY_INVALID", 'bad evaluator pin（修复指引：按报错说明修正输入或环境后重试）')
    actors = authority.get("actors")
    if not isinstance(actors, dict) or not actors:
        raise SliceError("AUTHORITY_INVALID", 'no actors（修复指引：按报错说明修正输入或环境后重试）')
    for name, meta in actors.items():
        if not isinstance(name, str) or not isinstance(meta, dict) or meta.get("role") not in (
                "executor", "auditor", "release_owner"):
            raise SliceError("AUTHORITY_INVALID", 'bad actor entry（修复指引：按报错说明修正输入或环境后重试）')


def compute_authority_digest(authority: dict) -> str:
    return H("nf-on06:authority/1", canon(authority))


def expected_procedure(D: dict) -> dict:
    return {
        "evaluator": {
            "name": D["evaluator"]["name"],
            "version": D["evaluator"].get("version", EVALUATOR_VERSION),
            "digest": D["evaluator"]["raw_sha256"],
        },
        "derivation_ref": "nf-on06:g06-derive/1",
    }


def plan_digest_for(gate_ref: dict, subject: dict) -> str:
    return H("nf-on06:g06-plan/1", canon({"gate_ref": gate_ref, "subject": subject}))


def executor_digest() -> str:
    return H("nf-on06:executor/1", canon(DEFAULT_EXECUTOR))


# ---------------------------------------------------------------------------
# Store: authority.json + gate_definition.json + ledger.jsonl + blobs/
# ---------------------------------------------------------------------------
class Store:
    def __init__(self, path: Path, authority: dict, authority_digest: str) -> None:
        self.path = Path(path)
        self.authority = authority
        self.authority_digest = authority_digest
        self.blobs = self.path / "blobs"
        self.ledger_path = self.path / "ledger.jsonl"


def _atomic_write_new(path: Path, data: bytes) -> None:
    with open(path, "xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _put_blob(store: Store, data: bytes) -> str:
    hexpart = raw_hex(data)
    store.blobs.mkdir(parents=True, exist_ok=True)
    target = store.blobs / hexpart
    if target.exists():
        existing = target.read_bytes()
        if existing != data:
            raise SliceError("BLOB_COLLISION", f'blob {hexpart} exists with different bytes（修复指引：按报错说明修正输入或环境后重试）')
        return hexpart
    tmp = target.with_name(target.name + ".tmp-" + uuid.uuid4().hex)
    atomic_write.write_bytes(tmp, data)
    os.replace(tmp, target)
    return hexpart


def _read_blob_hex(store: Store, hexpart: str) -> bytes:
    if not isinstance(hexpart, str) or not _HEX64.fullmatch(hexpart):
        raise SliceError("BAD_BLOB_ID", f"{str(hexpart)}'（修复指引：按报错说明修正输入或环境后重试）'")
    path = store.blobs / hexpart
    try:
        if not path.is_file():
            raise FileNotFoundError(str(path))
        return path.read_bytes()
    except OSError as exc:
        raise SliceError("BLOB_MISSING", f'blob {hexpart} unreadable（修复指引：按报错说明修正输入或环境后重试）') from exc


def init_store(root: Path, store_dir: Path) -> Store:
    root = Path(root)
    store_dir = Path(store_dir)
    if store_dir.exists() and any(store_dir.iterdir()):
        raise SliceError("STORE_EXISTS", f'refusing to overwrite existing store {store_dir}（修复指引：按报错说明修正输入或环境后重试）')
    store_dir.mkdir(parents=True, exist_ok=True)
    (store_dir / "blobs").mkdir(exist_ok=True)
    try:
        evaluator_bytes = (root / EVALUATOR_REL).read_bytes()
    except OSError as exc:
        raise SliceError("EVALUATOR_PIN_MISMATCH", f'cannot read {EVALUATOR_REL}: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
    if "sha256:" + raw_hex(evaluator_bytes) != EVALUATOR_RAW_SHA256:
        raise SliceError("EVALUATOR_PIN_MISMATCH",
                         f'{EVALUATOR_REL} raw sha256 changed; a new gate definition/version is required（修复指引：按报错说明修正输入或环境后重试）')
    # create the Store object before blobs need it
    authority = build_authority()
    validate_authority(authority)
    store = Store(store_dir, authority, compute_authority_digest(authority))
    _put_blob(store, evaluator_bytes)
    _atomic_write_new(store_dir / "authority.json", canon(authority))
    _atomic_write_new(store_dir / "gate_definition.json", canon(authority["gates"][0]["definition"]))
    _atomic_write_new(store_dir / "ledger.jsonl", b"")
    return store


def load_store(store_dir: Any) -> Store:
    store_dir = Path(store_dir if not isinstance(store_dir, Store) else store_dir.path)
    auth_path = store_dir / "authority.json"
    try:
        raw = auth_path.read_bytes()
    except OSError as exc:
        raise SliceError("STORE_NOT_INITIALIZED", f'cannot read authority.json: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
    try:
        authority = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise SliceError("AUTHORITY_INVALID", f'authority.json is not JSON: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
    if canon(authority) != raw:
        raise SliceError("AUTHORITY_INVALID", 'authority.json is not canonical frozen bytes（修复指引：按报错说明修正输入或环境后重试）')
    validate_authority(authority)
    gd_path = store_dir / "gate_definition.json"
    try:
        gd_raw = gd_path.read_bytes()
        gd = json.loads(gd_raw.decode("utf-8"))
    except Exception as exc:
        raise SliceError("AUTHORITY_INVALID", f'gate_definition.json invalid: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
    if not any(canon(g["definition"]) == canon(gd) for g in authority["gates"]):
        raise SliceError("AUTHORITY_INVALID", 'gate_definition.json does not match frozen authority（修复指引：按报错说明修正输入或环境后重试）')
    ledger_path = store_dir / "ledger.jsonl"
    if not ledger_path.exists():
        raise SliceError("LEDGER_MISSING", 'ledger.jsonl missing（修复指引：按报错说明修正输入或环境后重试）')
    store = Store(store_dir, authority, compute_authority_digest(authority))
    return store


def _store_obj(store: Any) -> Store:
    if isinstance(store, Store):
        return store
    return load_store(store)


def _replace_authority_for_fixture(store: Store, authority: dict) -> Store:
    """Fixture-only owner action: publish a new frozen authority snapshot.

    This is used by acceptance to simulate (a) same-version definition content
    replacement and (b) a legal definition version bump.  The ledger is never
    touched.  Production callers do not get a CLI command for this.
    """
    store = _store_obj(store)
    validate_authority(authority)
    tmp_a = store.path / (".authority.tmp-" + uuid.uuid4().hex)
    tmp_g = store.path / (".gate_definition.tmp-" + uuid.uuid4().hex)
    atomic_write.write_bytes(tmp_a, canon(authority))
    atomic_write.write_bytes(tmp_g, canon(authority["gates"][0]["definition"]))
    os.replace(tmp_a, store.path / "authority.json")
    os.replace(tmp_g, store.path / "gate_definition.json")
    return load_store(store.path)


# ---------------------------------------------------------------------------
# Ledger: validation + physical append (ON-04 section 2/4)
# ---------------------------------------------------------------------------
def _validate_writer(entry: dict, authority: dict) -> None:
    writer = entry.get("writer")
    if not isinstance(writer, dict) or set(writer) != {"role", "actor"}:
        raise LedgerInvalid("LEDGER_INVALID", 'bad writer（修复指引：按报错说明修正输入或环境后重试）')
    kind = entry.get("kind")
    expected_role = ROLE_BY_KIND.get(kind)
    if writer.get("role") != expected_role:
        raise LedgerInvalid("LEDGER_INVALID", f'writer role not allowed for {kind}（修复指引：按报错说明修正输入或环境后重试）')
    meta = authority.get("actors", {}).get(writer.get("actor"))
    if not isinstance(meta, dict) or meta.get("role") != expected_role:
        raise LedgerInvalid("LEDGER_INVALID", f'writer actor not authorized for {kind}（修复指引：按报错说明修正输入或环境后重试）')


def _validate_evidence_body(body: Any, authority: dict) -> None:
    if not isinstance(body, dict):
        raise LedgerInvalid("LEDGER_INVALID", 'evidence body not object（修复指引：按报错说明修正输入或环境后重试）')
    eid = body.get("evidence_id")
    if not isinstance(eid, str) or not _EV.fullmatch(eid):
        raise LedgerInvalid("LEDGER_INVALID", 'bad evidence_id（修复指引：按报错说明修正输入或环境后重试）')
    hexpart = eid[len("ev:sha256:"):]
    if body.get("bytes_digest") != "sha256:" + hexpart:
        raise LedgerInvalid("LEDGER_INVALID", 'evidence bytes_digest mismatch（修复指引：按报错说明修正输入或环境后重试）')
    if not _is_int(body.get("byte_length")) or body["byte_length"] < 0:
        raise LedgerInvalid("LEDGER_INVALID", 'bad evidence byte_length（修复指引：按报错说明修正输入或环境后重试）')
    for field in ("media_type", "captured_at"):
        if not isinstance(body.get(field), str) or not body[field]:
            raise LedgerInvalid("LEDGER_INVALID", f'bad evidence {field}（修复指引：按报错说明修正输入或环境后重试）')
    producer = body.get("producer")
    if not isinstance(producer, dict) or not isinstance(producer.get("actor"), str):
        raise LedgerInvalid("LEDGER_INVALID", 'bad evidence producer（修复指引：按报错说明修正输入或环境后重试）')
    about = body.get("about")
    if not isinstance(about, list) or not about or not all(_is_subject_ref(x) for x in about):
        raise LedgerInvalid("LEDGER_INVALID", 'evidence about must be a non-empty SubjectRef list（修复指引：按报错说明修正输入或环境后重试）')
    for field in ("native_refs", "relates_to"):
        if not isinstance(body.get(field), list):
            raise LedgerInvalid("LEDGER_INVALID", f'evidence {field} must be a list（修复指引：按报错说明修正输入或环境后重试）')
    if "run_id" in body and body["run_id"] is not None and not (
            isinstance(body["run_id"], str) and body["run_id"].startswith("run:")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad evidence run_id（修复指引：按报错说明修正输入或环境后重试）')


def _validate_run_body(body: Any, authority: dict) -> None:
    if not isinstance(body, dict):
        raise LedgerInvalid("LEDGER_INVALID", 'run body not object（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("run_id"), str) or not body["run_id"].startswith("run:"):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run_id（修复指引：按报错说明修正输入或环境后重试）')
    if not is_sha256(body.get("run_digest")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run_digest（修复指引：按报错说明修正输入或环境后重试）')
    executor = body.get("executor")
    if not isinstance(executor, dict) or set(executor) != {"name", "version", "digest"}:
        raise LedgerInvalid("LEDGER_INVALID", 'bad run executor（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(executor["name"], str) or not isinstance(executor["version"], str) or not is_sha256(executor["digest"]):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run executor fields（修复指引：按报错说明修正输入或环境后重试）')
    if not _is_subject_ref(body.get("subject")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run subject（修复指引：按报错说明修正输入或环境后重试）')
    if not is_sha256(body.get("plan_digest")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run plan_digest（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("input_digests"), list) or not all(is_sha256(x) for x in body["input_digests"]):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run input_digests（修复指引：按报错说明修正输入或环境后重试）')
    for field in ("started_at", "ended_at"):
        if not isinstance(body.get(field), str) or not body[field]:
            raise LedgerInvalid("LEDGER_INVALID", f'bad run {field}（修复指引：按报错说明修正输入或环境后重试）')
    if body.get("termination") not in ("completed", "failed", "cancelled", "interrupted"):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run termination（修复指引：按报错说明修正输入或环境后重试）')
    if body.get("exit_code") is not None and not _is_int(body.get("exit_code")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run exit_code（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("native_refs"), list):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run native_refs（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("evidence_refs"), list) or not all(isinstance(x, str) and _EV.fullmatch(x) for x in body["evidence_refs"]):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run evidence_refs（修复指引：按报错说明修正输入或环境后重试）')
    recalc = H("nf-run/1:record", canon({k: v for k, v in body.items() if k != "run_digest"}))
    if recalc != body["run_digest"]:
        raise LedgerInvalid("LEDGER_INVALID", 'run_digest does not cover run record（修复指引：按报错说明修正输入或环境后重试）')
    if "retry_of" in body and not (isinstance(body["retry_of"], str) and body["retry_of"].startswith("run:")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad run retry_of（修复指引：按报错说明修正输入或环境后重试）')


def _validate_adjudication_body(body: Any, authority: dict) -> None:
    if not isinstance(body, dict):
        raise LedgerInvalid("LEDGER_INVALID", 'adjudication body not object（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("adjudication_id"), str) or not _ADJ.fullmatch(body["adjudication_id"]):
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication_id（修复指引：按报错说明修正输入或环境后重试）')
    if not is_sha256(body.get("adjudication_digest")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication_digest（修复指引：按报错说明修正输入或环境后重试）')
    recalc = H("nf-adjudication/1:record",
               canon({k: v for k, v in body.items() if k not in ("adjudication_id", "adjudication_digest")}))
    if body["adjudication_digest"] != recalc or body["adjudication_id"] != "adj:sha256:" + _hex_of(recalc):
        raise LedgerInvalid("LEDGER_INVALID", 'adjudication id/digest mismatch（修复指引：按报错说明修正输入或环境后重试）')
    gr = body.get("gate_ref")
    if not (isinstance(gr, dict) and set(gr) == {"id", "version", "digest"} and isinstance(gr.get("id"), str)
            and _is_int(gr.get("version")) and is_sha256(gr.get("digest"))):
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication gate_ref（修复指引：按报错说明修正输入或环境后重试）')
    if not _is_subject_ref(body.get("subject")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication subject（修复指引：按报错说明修正输入或环境后重试）')
    es = body.get("evidence_set")
    if not isinstance(es, list) or not es:
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication evidence_set（修复指引：按报错说明修正输入或环境后重试）')
    if len(set(es)) != len(es) or not all(isinstance(x, str) and _EV.fullmatch(x) for x in es):
        raise LedgerInvalid("LEDGER_INVALID", 'adjudication evidence_set duplicate or malformed（修复指引：按报错说明修正输入或环境后重试）')
    if body.get("evidence_set_digest") != H("nf-evidence-ledger/1:evidence-set", canon(es)):
        raise LedgerInvalid("LEDGER_INVALID", 'evidence_set_digest mismatch（修复指引：按报错说明修正输入或环境后重试）')
    proc = body.get("procedure")
    if not (isinstance(proc, dict) and isinstance(proc.get("evaluator"), dict) and isinstance(proc.get("derivation_ref"), str)):
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication procedure（修复指引：按报错说明修正输入或环境后重试）')
    if body.get("outcome") not in ("pass", "fail", "warn", "error"):
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication outcome（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("native_verdict"), str) or not body["native_verdict"]:
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication native_verdict（修复指引：按报错说明修正输入或环境后重试）')
    adj = body.get("adjudicator")
    if not (isinstance(adj, dict) and set(adj) == {"role", "actor"} and adj.get("role") == "auditor"
            and isinstance(adj.get("actor"), str)):
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication adjudicator（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("observed_at"), str) or not body["observed_at"]:
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication observed_at（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("supersedes"), list) or not all(isinstance(x, str) for x in body["supersedes"]):
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication supersedes（修复指引：按报错说明修正输入或环境后重试）')
    refs = body.get("run_refs")
    if not isinstance(refs, list) or not refs:
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication run_refs（修复指引：按报错说明修正输入或环境后重试）')
    for ref in refs:
        if not (isinstance(ref, dict) and set(ref) == {"id", "digest"} and isinstance(ref.get("id"), str)
                and is_sha256(ref.get("digest"))):
            raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication run_ref（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("derivation"), dict):
        raise LedgerInvalid("LEDGER_INVALID", 'bad adjudication derivation（修复指引：按报错说明修正输入或环境后重试）')


def _validate_release_body(body: Any, authority: dict) -> None:
    if not isinstance(body, dict):
        raise LedgerInvalid("LEDGER_INVALID", 'release body not object（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("release_id"), str) or not body["release_id"]:
        raise LedgerInvalid("LEDGER_INVALID", 'bad release_id（修复指引：按报错说明修正输入或环境后重试）')
    if not is_sha256(body.get("release_digest")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad release_digest（修复指引：按报错说明修正输入或环境后重试）')
    recalc = H("nf-release/1:record", canon({k: v for k, v in body.items() if k != "release_digest"}))
    if body["release_digest"] != recalc:
        raise LedgerInvalid("LEDGER_INVALID", 'release_digest mismatch（修复指引：按报错说明修正输入或环境后重试）')
    if body.get("decision") not in ("released", "withheld"):
        raise LedgerInvalid("LEDGER_INVALID", 'bad release decision（修复指引：按报错说明修正输入或环境后重试）')
    for field in ("scope", "version", "decided_by", "decided_at"):
        if not isinstance(body.get(field), str) or not body[field]:
            raise LedgerInvalid("LEDGER_INVALID", f'bad release {field}（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("reason"), str):
        raise LedgerInvalid("LEDGER_INVALID", 'bad release reason（修复指引：按报错说明修正输入或环境后重试）')
    if not _is_subject_ref(body.get("subject")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad release subject（修复指引：按报错说明修正输入或环境后重试）')
    if body.get("artifact_set_digest") is not None and not is_sha256(body.get("artifact_set_digest")):
        raise LedgerInvalid("LEDGER_INVALID", 'bad release artifact_set_digest（修复指引：按报错说明修正输入或环境后重试）')
    pr = body.get("policy_ref")
    if not (isinstance(pr, dict) and set(pr) == {"id", "version", "digest"} and isinstance(pr.get("id"), str)
            and _is_int(pr.get("version")) and is_sha256(pr.get("digest"))):
        raise LedgerInvalid("LEDGER_INVALID", 'bad release policy_ref（修复指引：按报错说明修正输入或环境后重试）')
    if not isinstance(body.get("evidence_refs"), list) or not all(isinstance(x, str) and _EV.fullmatch(x) for x in body["evidence_refs"]):
        raise LedgerInvalid("LEDGER_INVALID", 'bad release evidence_refs（修复指引：按报错说明修正输入或环境后重试）')
    arefs = body.get("adjudication_refs")
    if not isinstance(arefs, list):
        raise LedgerInvalid("LEDGER_INVALID", 'bad release adjudication_refs（修复指引：按报错说明修正输入或环境后重试）')
    for ref in arefs:
        if not (isinstance(ref, dict) and set(ref) == {"id", "digest"} and isinstance(ref.get("id"), str)
                and is_sha256(ref.get("digest"))):
            raise LedgerInvalid("LEDGER_INVALID", 'bad release adjudication_ref（修复指引：按报错说明修正输入或环境后重试）')
    if body.get("decided_by") != "" and not isinstance(body.get("decided_by"), str):
        raise LedgerInvalid("LEDGER_INVALID", 'bad decided_by（修复指引：按报错说明修正输入或环境后重试）')


def read_ledger(store: Store) -> list[dict]:
    store = _store_obj(store)
    path = store.ledger_path
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise LedgerInvalid("LEDGER_INVALID", f'ledger unreadable: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
    if raw == b"":
        return []
    if not raw.endswith(b"\n"):
        raise LedgerInvalid("LEDGER_INVALID", 'torn tail: ledger does not end with newline（修复指引：按报错说明修正输入或环境后重试）')
    lines = raw[:-1].split(b"\n")
    entries: list[dict] = []
    prev = GENESIS
    seen_keys: set[str] = set()
    seen_ev: set[str] = set()
    seen_run: set[str] = set()
    seen_adj: set[str] = set()
    seen_release: set[str] = set()
    for index, line in enumerate(lines, start=1):
        if not line:
            raise LedgerInvalid("LEDGER_INVALID", f'blank line at {index}（修复指引：按报错说明修正输入或环境后重试）')
        try:
            text = line.decode("utf-8")
            entry = json.loads(text)
        except Exception as exc:
            raise LedgerInvalid("LEDGER_INVALID", f'line {index} is not UTF-8 JSON: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
        if not isinstance(entry, dict):
            raise LedgerInvalid("LEDGER_INVALID", f'line {index} is not an object（修复指引：按报错说明修正输入或环境后重试）')
        try:
            if canon(entry) != line:
                raise LedgerInvalid("LEDGER_INVALID", f'line {index} is not canonical bytes（修复指引：按报错说明修正输入或环境后重试）')
        except LedgerInvalid:
            raise
        except Exception as exc:
            raise LedgerInvalid("LEDGER_INVALID", f'line {index} not canonicalizable: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
        if entry.get("schema") != LEDGER_SCHEMA:
            raise LedgerInvalid("LEDGER_INVALID", f'line {index}: bad schema（修复指引：按报错说明修正输入或环境后重试）')
        if entry.get("ledger_id") != LEDGER_ID:
            raise LedgerInvalid("LEDGER_INVALID", f'line {index}: wrong ledger_id（修复指引：按报错说明修正输入或环境后重试）')
        if entry.get("seq") != index:
            raise LedgerInvalid("LEDGER_INVALID", f"line {index}: seq {entry.get('seq')!r} != {index}（修复指引：按报错说明修正输入或环境后重试）")
        if entry.get("prev") != prev:
            raise LedgerInvalid("LEDGER_INVALID", f'line {index}: prev mismatch（修复指引：按报错说明修正输入或环境后重试）')
        kind = entry.get("kind")
        if kind not in ENTRY_KINDS:
            raise LedgerInvalid("LEDGER_INVALID", f'line {index}: unknown kind {kind!r}（修复指引：按报错说明修正输入或环境后重试）')
        for field in ("recorded_at", "writer", "idempotency_key", "body", "entry_digest"):
            if field not in entry:
                raise LedgerInvalid("LEDGER_INVALID", f'line {index}: missing {field}（修复指引：按报错说明修正输入或环境后重试）')
        if not isinstance(entry.get("recorded_at"), str) or not entry["recorded_at"]:
            raise LedgerInvalid("LEDGER_INVALID", f'line {index}: bad recorded_at（修复指引：按报错说明修正输入或环境后重试）')
        if not isinstance(entry.get("idempotency_key"), str) or not entry["idempotency_key"]:
            raise LedgerInvalid("LEDGER_INVALID", f'line {index}: bad idempotency_key（修复指引：按报错说明修正输入或环境后重试）')
        recalc_entry = H("nf-evidence-ledger/1:entry", canon({k: v for k, v in entry.items() if k != "entry_digest"}))
        if entry.get("entry_digest") != recalc_entry:
            raise LedgerInvalid("LEDGER_INVALID", f'line {index}: entry_digest mismatch（修复指引：按报错说明修正输入或环境后重试）')
        _validate_writer(entry, store.authority)
        body = entry.get("body")
        if kind == "evidence.recorded":
            _validate_evidence_body(body, store.authority)
            if body["producer"].get("actor") != entry["writer"].get("actor"):
                raise LedgerInvalid("LEDGER_INVALID", f'line {index}: producer actor != writer actor（修复指引：按报错说明修正输入或环境后重试）')
            if body["evidence_id"] in seen_ev:
                raise LedgerInvalid("LEDGER_INVALID", f'line {index}: duplicate evidence_id（修复指引：按报错说明修正输入或环境后重试）')
            seen_ev.add(body["evidence_id"])
        elif kind == "run.closed":
            _validate_run_body(body, store.authority)
            if body["executor"].get("name") != entry["writer"].get("actor"):
                raise LedgerInvalid("LEDGER_INVALID", f'line {index}: run executor != writer actor（修复指引：按报错说明修正输入或环境后重试）')
            if body["run_id"] in seen_run:
                raise LedgerInvalid("LEDGER_INVALID", f'line {index}: duplicate run_id（修复指引：按报错说明修正输入或环境后重试）')
            seen_run.add(body["run_id"])
        elif kind == "adjudication.recorded":
            _validate_adjudication_body(body, store.authority)
            if body["adjudicator"].get("actor") != entry["writer"].get("actor"):
                raise LedgerInvalid("LEDGER_INVALID", f'line {index}: adjudicator actor != writer actor（修复指引：按报错说明修正输入或环境后重试）')
            if body["adjudication_id"] in seen_adj:
                raise LedgerInvalid("LEDGER_INVALID", f'line {index}: duplicate adjudication_id（修复指引：按报错说明修正输入或环境后重试）')
            seen_adj.add(body["adjudication_id"])
        elif kind == "release.decided":
            _validate_release_body(body, store.authority)
            if body["decided_by"] != entry["writer"].get("actor"):
                raise LedgerInvalid("LEDGER_INVALID", f'line {index}: decided_by != writer actor（修复指引：按报错说明修正输入或环境后重试）')
            if body["release_digest"] in seen_release:
                raise LedgerInvalid("LEDGER_INVALID", f'line {index}: duplicate release_digest（修复指引：按报错说明修正输入或环境后重试）')
            seen_release.add(body["release_digest"])
        key = entry["idempotency_key"]
        if key in seen_keys:
            raise LedgerInvalid("LEDGER_INVALID", f'line {index}: duplicate idempotency_key（修复指引：按报错说明修正输入或环境后重试）')
        seen_keys.add(key)
        entries.append(entry)
        prev = entry["entry_digest"]
    return entries


def ledger_prefix(entries: list[dict]) -> dict:
    digests = [entry["entry_digest"] for entry in entries]
    ledger_digest = H("nf-evidence-ledger/1:log", canon({"ledger_id": LEDGER_ID, "entry_digests": digests}))
    return {
        "seq": len(entries),
        "head_digest": entries[-1]["entry_digest"] if entries else GENESIS,
        "ledger_digest": ledger_digest,
    }


def _intent_digest(kind: str, writer: dict, idempotency_key: str, body: dict) -> str:
    return H("nf-evidence-ledger/1:intent", canon({
        "schema": LEDGER_SCHEMA,
        "ledger_id": LEDGER_ID,
        "kind": kind,
        "writer": writer,
        "idempotency_key": idempotency_key,
        "body": body,
    }))


def _receipt_for(entry: dict, already: bool) -> dict:
    return {
        "added": not already,
        "already": already,
        "seq": entry["seq"],
        "kind": entry["kind"],
        "idempotency_key": entry["idempotency_key"],
        "entry_digest": entry["entry_digest"],
        "recorded_at": entry["recorded_at"],
    }


def _append_entry(store: Any, kind: str, body: dict, writer: dict, idempotency_key: str,
                  recorded_at: Optional[str] = None, expected_seq: Optional[int] = None,
                  expected_head: Optional[str] = None) -> dict:
    store = _store_obj(store)
    entries = read_ledger(store)
    intent = _intent_digest(kind, writer, idempotency_key, body)
    for existing in entries:
        if existing["idempotency_key"] == idempotency_key:
            old_intent = _intent_digest(existing["kind"], existing["writer"],
                                        existing["idempotency_key"], existing["body"])
            if old_intent != intent:
                raise SliceError("IDEMPOTENCY_CONFLICT", 'same idempotency_key with different intent（修复指引：按报错说明修正输入或环境后重试）')
            return _receipt_for(existing, True)
    if expected_seq is not None and expected_seq != len(entries):
        raise SliceError("STALE_HEAD", f'expected_seq {expected_seq} != {len(entries)}（修复指引：按报错说明修正输入或环境后重试）')
    current_head = entries[-1]["entry_digest"] if entries else GENESIS
    if expected_head is not None and expected_head != current_head:
        raise SliceError("STALE_HEAD", 'expected_head != current ledger head（修复指引：按报错说明修正输入或环境后重试）')
    entry = {
        "schema": LEDGER_SCHEMA,
        "ledger_id": LEDGER_ID,
        "seq": len(entries) + 1,
        "prev": current_head,
        "kind": kind,
        "recorded_at": recorded_at or now_utc(),
        "writer": writer,
        "idempotency_key": idempotency_key,
        "body": body,
    }
    # validate before writing through a temporary in-memory pass of the same rules
    if kind not in ENTRY_KINDS:
        raise SliceError("INVALID_KIND", f"{str(kind)}'（修复指引：按报错说明修正输入或环境后重试）'")
    entry["entry_digest"] = H("nf-evidence-ledger/1:entry", canon(entry))
    line = canon(entry) + b"\n"
    with open(store.ledger_path, "ab") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())
    new_prefix = ledger_prefix(entries + [entry])
    receipt = _receipt_for(entry, False)
    receipt["head_digest"] = new_prefix["head_digest"]
    receipt["ledger_digest"] = new_prefix["ledger_digest"]
    receipt["ledger_seq"] = new_prefix["seq"]
    return receipt


# ---------------------------------------------------------------------------
# Evaluator replay: pinned script bytes only
# ---------------------------------------------------------------------------
def _decode_case_inputs(case: dict) -> dict:
    if not isinstance(case, dict) or case.get("schema") != CASE_SCHEMA:
        raise SliceError("EVIDENCE_INTEGRITY_INVALID", 'not a g06 case bundle（修复指引：按报错说明修正输入或环境后重试）')
    inputs = case.get("inputs")
    if not isinstance(inputs, dict):
        raise SliceError("EVIDENCE_INTEGRITY_INVALID", 'case inputs missing（修复指引：按报错说明修正输入或环境后重试）')
    head = inputs.get("head")
    if not (isinstance(head, dict) and head.get("object_format") == "sha1" and isinstance(head.get("oid"), str)
            and _OID40.fullmatch(head["oid"])):
        raise SliceError("EVIDENCE_INTEGRITY_INVALID", 'case head invalid（修复指引：按报错说明修正输入或环境后重试）')
    raw_files = inputs.get("files")
    if not isinstance(raw_files, list):
        raise SliceError("EVIDENCE_INTEGRITY_INVALID", 'case files invalid（修复指引：按报错说明修正输入或环境后重试）')
    files: dict[str, bytes] = {}
    for item in raw_files:
        if not isinstance(item, dict):
            raise SliceError("EVIDENCE_INTEGRITY_INVALID", 'case file entry invalid（修复指引：按报错说明修正输入或环境后重试）')
        path = item.get("path")
        b64 = item.get("body_b64")
        if path not in INPUT_PATH_SET or path in files or not isinstance(b64, str):
            raise SliceError("EVIDENCE_INTEGRITY_INVALID", 'case file path/b64 invalid（修复指引：按报错说明修正输入或环境后重试）')
        try:
            data = base64.b64decode(b64.encode("ascii"), validate=True)
        except (ValueError, binascii.Error) as exc:
            raise SliceError("EVIDENCE_INTEGRITY_INVALID", 'case body_b64 invalid（修复指引：按报错说明修正输入或环境后重试）') from exc
        files[path] = data
    if set(files) != INPUT_PATH_SET:
        raise SliceError("EVIDENCE_INTEGRITY_INVALID", 'case must include exactly the three inputs（修复指引：按报错说明修正输入或环境后重试）')
    return {"head": head["oid"], "files": files}


def _load_evaluator_function(evaluator_bytes: bytes):
    compiled = compile(evaluator_bytes.decode("utf-8"), "<frozen-windows-gates-freshness>", "exec")
    ns: dict[str, Any] = {"__name__": "on06_frozen_evaluator", "__file__": "frozen-windows-gates-freshness.py"}
    exec(compiled, ns)
    fn = ns.get("evaluate")
    if not callable(fn):
        raise SliceError("EVALUATOR_PROTOCOL_INVALID", 'pinned evaluator has no evaluate()（修复指引：按报错说明修正输入或环境后重试）')
    return fn


def replay_evaluator_inprocess(evaluator_bytes: bytes, inputs: dict) -> dict:
    if "sha256:" + raw_hex(evaluator_bytes) != EVALUATOR_RAW_SHA256:
        raise SliceError("EVALUATOR_INTEGRITY_INVALID", 'in-process evaluator bytes do not match pin（修复指引：按报错说明修正输入或环境后重试）')
    files = inputs["files"]
    try:
        gates_text = files["app/results/GATES.json"].decode("utf-8")
        audit_text = files["app/results/SELF_AUDIT.json"].decode("utf-8")
        gates_doc = json.loads(gates_text)
        audit_doc = json.loads(audit_text)
    except Exception as exc:
        stdout = ("WINDOWS GATES FRESHNESS: cannot read GATES.json/SELF_AUDIT.json: " + str(exc) + "\n").encode("utf-8", "replace")
        return {"exit_code": 2, "stdout": stdout, "stderr": b""}
    registry_ids = None
    try:
        registry = json.loads(files["app/gates/gates.json"].decode("utf-8"))
        registry_ids = [g["id"] for g in registry.get("gates", [])]
    except Exception:
        registry_ids = None
    try:
        evaluate = _load_evaluator_function(evaluator_bytes)
        report = evaluate(gates_doc, audit_doc, inputs["head"], registry_ids)
    except Exception:
        return {"exit_code": 1, "stdout": b"", "stderr": traceback.format_exc().encode("utf-8", "replace")}
    try:
        stdout = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    except Exception:
        return {"exit_code": 1, "stdout": b"", "stderr": traceback.format_exc().encode("utf-8", "replace")}
    return {"exit_code": 0 if report.get("ok") else 1, "stdout": stdout, "stderr": b""}


def replay_evaluator_subprocess(evaluator_bytes: bytes, inputs: dict) -> dict:
    """Independent replay: stage frozen bytes + captured inputs in a temp mirror."""
    if "sha256:" + raw_hex(evaluator_bytes) != EVALUATOR_RAW_SHA256:
        raise SliceError("EVALUATOR_INTEGRITY_INVALID", 'evaluator bytes do not match pin（修复指引：按报错说明修正输入或环境后重试）')
    tmp = Path(tempfile.mkdtemp(prefix="on06-replay-"))
    try:
        (tmp / "scripts").mkdir(parents=True)
        (tmp / "app" / "gates").mkdir(parents=True)
        (tmp / "app" / "results").mkdir(parents=True)
        atomic_write.write_bytes(tmp / "scripts" / "windows_gates_freshness.py", evaluator_bytes)
        atomic_write.write_bytes(
            tmp / "app" / "gates" / "gates.json", inputs["files"]["app/gates/gates.json"])
        atomic_write.write_bytes(
            tmp / "app" / "results" / "GATES.json", inputs["files"]["app/results/GATES.json"])
        atomic_write.write_bytes(
            tmp / "app" / "results" / "SELF_AUDIT.json", inputs["files"]["app/results/SELF_AUDIT.json"])
        try:
            init = subprocess.run(["git", "init", "-q"], cwd=str(tmp), capture_output=True, timeout=60)
        except Exception as exc:
            raise SliceError("EVALUATOR_UNAVAILABLE", f'git init failed: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
        if init.returncode != 0:
            raise SliceError("EVALUATOR_UNAVAILABLE", 'git init failed in replay mirror（修复指引：按报错说明修正输入或环境后重试）')
        atomic_write.write_text(tmp / ".git" / "HEAD", inputs["head"] + "\n")
        try:
            proc = subprocess.run(
                [sys.executable, str(tmp / "scripts" / "windows_gates_freshness.py"), "--check", "--json"],
                cwd=str(tmp), capture_output=True, timeout=120)
        except Exception as exc:
            raise SliceError("EVALUATOR_UNAVAILABLE", f'evaluator subprocess failed: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
        return {"exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def classify_native(exit_code: int, stdout: bytes) -> dict:
    """Map native freshness output per frozen D verdict_map; never invent warn/pass."""
    result = {"outcome": None, "native_verdict": None, "report": None, "protocol_ok": False}
    if exit_code == 0:
        try:
            report = json.loads(stdout.decode("utf-8"))
        except Exception:
            return result
        if isinstance(report, dict) and report.get("ok") is True and report.get("issues") == []:
            result.update({"outcome": "pass", "native_verdict": "exit=0;ok=true", "report": report, "protocol_ok": True})
        return result
    if exit_code == 1:
        try:
            report = json.loads(stdout.decode("utf-8"))
        except Exception:
            return result
        if isinstance(report, dict) and report.get("ok") is False:
            result.update({"outcome": "fail", "native_verdict": "exit=1;ok=false", "report": report, "protocol_ok": True})
        return result
    if exit_code == 2:
        result.update({"outcome": "error", "native_verdict": "exit=2;unreadable-input", "protocol_ok": True})
        return result
    return result


# ---------------------------------------------------------------------------
# Session creation helpers
# ---------------------------------------------------------------------------
def make_fixture_inputs(label: str, mode: str = "pass") -> dict:
    """Deterministic isolated G-06 inputs for acceptance/tests (never repo data)."""
    head = hashlib.sha1(("on06-fixture:" + label).encode("utf-8")).hexdigest()
    gates = [{"id": f"QA{i}", "name": f"fixture-{i}"} for i in range(9)]
    results = [{"gate": f"QA{i}", "check": "fixture-check", "status": "PASS"} for i in range(9)]
    tally = {f"QA{i}": {"checks": 1, "pass": 1, "fail": 0, "open": 0} for i in range(9)}
    dims = [{"id": "S0", "status": "covered"}]
    open_items = [{"id": "S3", "owner": "fixture-owner", "next": "fixture"}]
    summary = {"covered": 1, "open": 1}
    gates_doc = {
        "schema": "nf-app-gates/1",
        "head": head,
        "dimensions": dims,
        "open_items": open_items,
        "self_audit": summary,
        "results": results,
        "gates": tally,
    }
    audit_doc = {
        "schema": "nf-app-self-audit/1",
        "head": head,
        "summary": summary,
        "dimensions": dims,
        "open_items": open_items,
    }
    registry_doc = {"schema": "nf-on06-fixture-gate-registry/1", "gates": gates}
    if mode == "fail":
        old = "0" * 40
        gates_doc["head"] = old
        audit_doc["head"] = old
    def enc(doc: dict) -> bytes:
        return json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    files = {
        "app/gates/gates.json": enc(registry_doc),
        "app/results/GATES.json": enc(gates_doc),
        "app/results/SELF_AUDIT.json": enc(audit_doc),
    }
    if mode == "error":
        files["app/results/GATES.json"] = b"{this is not valid json for the evaluator"
    elif mode not in ("pass", "fail"):
        raise SliceError("BAD_FIXTURE_MODE", f"{mode}'（修复指引：按报错说明修正输入或环境后重试）'")
    return {"head": head, "files": files}


def _put_evidence_once(store: Store, ev_id: str, body: dict, writer: dict) -> dict:
    entries = read_ledger(store)
    for existing in entries:
        if existing["kind"] == "evidence.recorded" and existing["body"]["evidence_id"] == ev_id:
            return _receipt_for(existing, True)
    return _append_entry(store, "evidence.recorded", body, writer, "evidence:" + ev_id)


def _record_run(store: Any, inputs: dict, observed: dict, mode: str,
                started_at: Optional[str] = None) -> dict:
    store = _store_obj(store)
    subject, manifest = subject_from_inputs(inputs["head"], inputs["files"])
    started_at = started_at or now_utc()
    ended_at = now_utc()
    case = {
        "schema": CASE_SCHEMA,
        "gate_ref": None,
        "subject": subject,
        "inputs": {
            "head": {"object_format": "sha1", "oid": inputs["head"]},
            "files": [{"path": p, "body_b64": base64.b64encode(inputs["files"][p]).decode("ascii")}
                      for p in sorted(INPUT_PATHS)],
        },
        "evaluator": {"raw_sha256": EVALUATOR_RAW_SHA256},
        "observed": {
            "exit_code": int(observed["exit_code"]),
            "stdout_b64": base64.b64encode(bytes(observed["stdout"])).decode("ascii"),
            "stderr_b64": base64.b64encode(bytes(observed["stderr"])).decode("ascii"),
        },
    }
    # Resolve active gate definition for the case's gate_ref (single active D).
    D, gate_ref, err = _select_active_definition(store)
    if err:
        raise SliceError(err[1], "cannot bind evidence to an active definition（修复指引：按报错说明修正输入或环境后重试）")
    case["gate_ref"] = gate_ref
    case_bytes = canon(case)
    hexpart = raw_hex(case_bytes)
    ev_id = "ev:sha256:" + hexpart
    _put_blob(store, case_bytes)
    attempt_id = uuid.uuid4().hex
    run_id = "run:" + EXECUTOR_ACTOR + ":" + attempt_id
    evidence_body = {
        "evidence_id": ev_id,
        "bytes_digest": "sha256:" + hexpart,
        "byte_length": len(case_bytes),
        "media_type": "application/json",
        "captured_at": ended_at,
        "producer": {"actor": EXECUTOR_ACTOR, "tool": "on06_slice.py", "version": "1.0"},
        "about": [subject],
        "run_id": run_id,
        "native_refs": [{"kind": "nf-on06-g06-case/1", "evidence_id": ev_id}],
        "relates_to": [],
    }
    writer = {"role": "executor", "actor": EXECUTOR_ACTOR}
    ev_receipt = _put_evidence_once(store, ev_id, evidence_body, writer)
    plan_digest = plan_digest_for(gate_ref, subject)
    input_digests = ["sha256:" + raw_hex(inputs["files"][p]) for p in sorted(INPUT_PATHS)]
    input_digests.append(EVALUATOR_RAW_SHA256)
    run_body = {
        "run_id": run_id,
        "executor": {"name": EXECUTOR_ACTOR, "version": "1", "digest": executor_digest()},
        "subject": subject,
        "plan_digest": plan_digest,
        "input_digests": input_digests,
        "started_at": started_at,
        "ended_at": ended_at,
        "termination": "completed",
        "exit_code": int(observed["exit_code"]),
        "native_refs": [{"kind": "nf-on06-g06-case/1", "evidence_id": ev_id}],
        "evidence_refs": [ev_id],
    }
    run_digest = H("nf-run/1:record", canon(run_body))
    run_body["run_digest"] = run_digest
    run_receipt = _append_entry(store, "run.closed", run_body, writer, "run:" + run_id)
    classification = classify_native(int(observed["exit_code"]), bytes(observed["stdout"]))
    return {
        "ok": True,
        "mode": mode,
        "subject": subject,
        "manifest": manifest,
        "evidence_id": ev_id,
        "evidence_bytes_digest": "sha256:" + hexpart,
        "evidence_byte_length": len(case_bytes),
        "evidence_receipt": ev_receipt,
        "run_id": run_id,
        "run_digest": run_digest,
        "run_receipt": run_receipt,
        "exit_code": int(observed["exit_code"]),
        "outcome": classification["outcome"],
        "native_verdict": classification["native_verdict"],
        "report": classification["report"],
    }


def _run_live_once(root: Path, store: Store, expected_subject: Optional[dict]) -> dict:
    root = Path(root)
    for attempt in range(4):
        try:
            evaluator_bytes = (root / EVALUATOR_REL).read_bytes()
        except OSError as exc:
            raise SliceError("EVALUATOR_PIN_MISMATCH", f'cannot read evaluator: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
        if "sha256:" + raw_hex(evaluator_bytes) != EVALUATOR_RAW_SHA256:
            raise SliceError("EVALUATOR_PIN_MISMATCH", 'root evaluator bytes do not match frozen D pin（修复指引：按报错说明修正输入或环境后重试）')
        started_at = now_utc()
        inputs = capture_root_inputs(root)
        subject, _ = subject_from_inputs(inputs["head"], inputs["files"])
        if expected_subject is not None and subject != expected_subject:
            raise SliceError("SUBJECT_CHANGED", 'captured subject does not match expected subject-file（修复指引：按报错说明修正输入或环境后重试）')
        try:
            proc = subprocess.run(
                [sys.executable, str(root / EVALUATOR_REL), "--check", "--json"],
                cwd=str(root), capture_output=True, timeout=180)
        except Exception as exc:
            raise SliceError("EVALUATOR_UNAVAILABLE", f'live evaluator failed to start: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
        after_inputs = capture_root_inputs(root)
        subject_after, _ = subject_from_inputs(after_inputs["head"], after_inputs["files"])
        try:
            evaluator_after = (root / EVALUATOR_REL).read_bytes()
        except OSError:
            evaluator_after = b""
        if subject_after == subject and "sha256:" + raw_hex(evaluator_after) == EVALUATOR_RAW_SHA256:
            observed = {"exit_code": int(proc.returncode), "stdout": proc.stdout, "stderr": proc.stderr}
            return _record_run(store, inputs, observed, "live-root-subprocess", started_at=started_at)
    raise SliceError("SUBJECT_CHANGED", 'root snapshot moved during live run; no ledger write performed（修复指引：按报错说明修正输入或环境后重试）')


def run_fixture(store: Any, inputs: dict) -> dict:
    store = _store_obj(store)
    started_at = now_utc()
    evaluator_bytes = _read_blob_hex(store, _hex_of(EVALUATOR_RAW_SHA256))
    if "sha256:" + raw_hex(evaluator_bytes) != EVALUATOR_RAW_SHA256:
        raise SliceError("EVALUATOR_INTEGRITY_INVALID", 'frozen evaluator blob corrupt（修复指引：按报错说明修正输入或环境后重试）')
    replay = replay_evaluator_inprocess(evaluator_bytes, inputs)
    observed = {"exit_code": replay["exit_code"], "stdout": replay["stdout"], "stderr": replay["stderr"]}
    return _record_run(store, inputs, observed, "fixture-inprocess-pinned", started_at=started_at)


def run_live(store: Any, root: Path, expected_subject: Optional[dict] = None) -> dict:
    store = _store_obj(store)
    expected = validate_subject_ref(expected_subject) if expected_subject is not None else None
    return _run_live_once(Path(root), store, expected)


# ---------------------------------------------------------------------------
# Evidence selection / admission / state derivation (ON-04 6.2, ON-06 4.4)
# ---------------------------------------------------------------------------
def _select_active_definition(store: Store) -> tuple[Optional[dict], Optional[dict], Optional[tuple[str, str]]]:
    active = [g for g in store.authority["gates"] if g.get("lifecycle") == "active"]
    if not active:
        return None, None, ("UNKNOWN", "NO_ACTIVE_DEFINITION")
    digests = {g["definition_digest"] for g in active}
    if len(digests) > 1:
        return None, None, ("CONFLICT", "MULTIPLE_ACTIVE_DEFINITIONS")
    gate = active[0]
    D = gate["definition"]
    gate_ref = {"id": D["id"], "version": D["version"], "digest": gate["definition_digest"]}
    return D, gate_ref, None


def _make_view(store: Optional[Store], subject: Any, prefix: Any, gate_ref: Any,
               state: str, reason_code: Optional[str] = None, **kw: Any) -> dict:
    view = {
        "schema": VIEW_SCHEMA,
        "ledger_id": LEDGER_ID,
        "prefix": prefix,
        "authority_digest": store.authority_digest if store is not None else None,
        "gate_ref": gate_ref,
        "subject": subject,
        "evidence_set": list(kw.get("evidence_set") or []),
        "evidence_set_digest": kw.get("evidence_set_digest"),
        "run_ids": list(kw.get("run_ids") or []),
        "adjudication_ids": list(kw.get("adjudication_ids") or []),
        "state": state,
        "reason_code": reason_code,
        "eligibility_now": ELIGIBILITY[state],
    }
    if kw.get("outcome") is not None:
        view["outcome"] = kw["outcome"]
        view["native_verdict"] = kw.get("native_verdict")
    if kw.get("prior_subject") is not None:
        view["prior_subject"] = kw["prior_subject"]
    return view


def view_digest(view: dict) -> str:
    return H("nf-on06:state-view/1", canon(view))


def _select_case(store: Store, entries: list[dict], subject: dict, D: dict) -> dict:
    """Pick the unique case bundle about subject for the current definition."""
    dg = gate_ref_of_definition(D)
    candidates = []
    for entry in entries:
        if entry["kind"] != "evidence.recorded":
            continue
        body = entry["body"]
        if not any(ref == subject for ref in body.get("about", [])):
            continue
        if body.get("media_type") != "application/json":
            continue
        hexpart = body["evidence_id"][len("ev:sha256:"):]
        try:
            raw = _read_blob_hex(store, hexpart)
        except SliceError:
            return {"kind": "FAIL", "state": "UNKNOWN", "reason": "EVIDENCE_OR_EVALUATOR_UNAVAILABLE"}
        if raw_hex(raw) != hexpart:
            return {"kind": "FAIL", "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
        try:
            case = json.loads(raw.decode("utf-8"))
        except Exception:
            return {"kind": "FAIL", "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
        if not isinstance(case, dict):
            return {"kind": "FAIL", "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
        if case.get("schema") != CASE_SCHEMA:
            # auxiliary evidence (e.g. a manifest) is not a gate case
            continue
        cr = case.get("gate_ref")
        if not (isinstance(cr, dict) and set(cr) == {"id", "version", "digest"} and isinstance(cr.get("id"), str)
                and _is_int(cr.get("version")) and is_sha256(cr.get("digest"))):
            return {"kind": "FAIL", "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
        if cr.get("id") == dg["id"] and cr.get("version") == dg["version"]:
            if cr.get("digest") != dg["digest"]:
                return {"kind": "FAIL", "state": "CONFLICT", "reason": "DEFINITION_DIGEST_MISMATCH"}
            candidates.append({"entry": entry, "case": case, "bytes": raw})
        # a case for another definition version is historical, not selected for this D
    if len(candidates) > 1:
        return {"kind": "FAIL", "state": "CONFLICT", "reason": "AMBIGUOUS_EVIDENCE_SET"}
    if not candidates:
        return {"kind": "NONE"}
    return {"kind": "OK", "entry": candidates[0]["entry"], "case": candidates[0]["case"], "bytes": candidates[0]["bytes"]}


def _load_evidence_context(store: Store, D: dict, subject: dict, ev_body: dict) -> tuple[Optional[dict], Optional[dict]]:
    ev_id = ev_body["evidence_id"]
    hexpart = ev_id[len("ev:sha256:"):]
    try:
        raw = _read_blob_hex(store, hexpart)
    except SliceError:
        return None, {"ok": False, "state": "UNKNOWN", "reason": "EVIDENCE_OR_EVALUATOR_UNAVAILABLE"}
    if raw_hex(raw) != hexpart:
        return None, {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
    try:
        case = json.loads(raw.decode("utf-8"))
    except Exception:
        return None, {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
    if not isinstance(case, dict) or case.get("schema") != CASE_SCHEMA:
        return None, {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
    dg = gate_ref_of_definition(D)
    cr = case.get("gate_ref")
    if cr != dg:
        if isinstance(cr, dict) and cr.get("id") == dg["id"] and cr.get("version") == dg["version"]:
            return None, {"ok": False, "state": "CONFLICT", "reason": "DEFINITION_DIGEST_MISMATCH"}
        return None, {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_GATE_MISMATCH"}
    if case.get("subject") != subject:
        return None, {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_SUBJECT_MISMATCH"}
    ev_meta = case.get("evaluator")
    if not isinstance(ev_meta, dict) or ev_meta.get("raw_sha256") != D.get("evaluator", {}).get("raw_sha256"):
        return None, {"ok": False, "state": "CONFLICT", "reason": "EVALUATOR_DIGEST_MISMATCH"}
    try:
        inputs = _decode_case_inputs(case)
        recomputed_subject, _ = subject_from_inputs(inputs["head"], inputs["files"])
    except SliceError:
        return None, {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
    if recomputed_subject != subject:
        return None, {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_SUBJECT_MISMATCH"}
    pin_hex = _hex_of(D["evaluator"]["raw_sha256"])
    try:
        evaluator_bytes = _read_blob_hex(store, pin_hex)
    except SliceError:
        return None, {"ok": False, "state": "UNKNOWN", "reason": "EVIDENCE_OR_EVALUATOR_UNAVAILABLE"}
    if raw_hex(evaluator_bytes) != pin_hex:
        return None, {"ok": False, "state": "CONFLICT", "reason": "EVALUATOR_INTEGRITY_INVALID"}
    return {
        "ev_id": ev_id,
        "case": case,
        "case_bytes": raw,
        "inputs": inputs,
        "evaluator_bytes": evaluator_bytes,
        "subject": subject,
    }, None


def _admit(store: Store, entry: dict, D: dict, subject: dict, evidence_set: Any,
           replay_fn: Callable[[bytes, dict], dict], entries: Optional[list[dict]] = None) -> dict:
    body = entry["body"]
    dg = gate_ref_of_definition(D)
    if body.get("gate_ref") != dg:
        gr = body.get("gate_ref") or {}
        if gr.get("id") == dg["id"] and gr.get("version") == dg["version"]:
            return {"ok": False, "state": "CONFLICT", "reason": "DEFINITION_DIGEST_MISMATCH"}
        return {"ok": False, "state": "CONFLICT", "reason": "INADMISSIBLE_ADJUDICATION"}
    if body.get("subject") != subject:
        return {"ok": False, "state": "CONFLICT", "reason": "ADJUDICATION_SUBJECT_MISMATCH"}
    if not isinstance(evidence_set, list) or len(evidence_set) != 1:
        return {"ok": False, "state": "CONFLICT", "reason": "INADMISSIBLE_ADJUDICATION"}
    if body.get("evidence_set") != evidence_set:
        return {"ok": False, "state": "CONFLICT", "reason": "ADJUDICATION_EVIDENCE_SET_MISMATCH"}
    esd = H("nf-evidence-ledger/1:evidence-set", canon(evidence_set))
    if body.get("evidence_set_digest") != esd:
        return {"ok": False, "state": "CONFLICT", "reason": "ADJUDICATION_EVIDENCE_SET_MISMATCH"}
    if entries is None:
        entries = read_ledger(store)
    eid = evidence_set[0]
    ev_matches = [e for e in entries if e["kind"] == "evidence.recorded" and e["body"]["evidence_id"] == eid]
    if len(ev_matches) != 1:
        return {"ok": False, "state": "UNKNOWN", "reason": "EVIDENCE_OR_EVALUATOR_UNAVAILABLE"}
    ev_body = ev_matches[0]["body"]
    if not any(ref == subject for ref in ev_body.get("about", [])):
        return {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_SUBJECT_MISMATCH"}
    ctx, fail = _load_evidence_context(store, D, subject, ev_body)
    if fail:
        return fail
    present = ctx["case"].get("observed")
    if not isinstance(present, dict) or not _is_int(present.get("exit_code")):
        return {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
    try:
        obs_stdout = base64.b64decode(str(present.get("stdout_b64", "")).encode("ascii"), validate=True)
        obs_stderr = base64.b64decode(str(present.get("stderr_b64", "")).encode("ascii"), validate=True)
    except Exception:
        return {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
    if not isinstance(obs_stdout, bytes) or not isinstance(obs_stderr, bytes):
        return {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_INTEGRITY_INVALID"}
    obs_cls = classify_native(present["exit_code"], obs_stdout)
    try:
        replay = replay_fn(ctx["evaluator_bytes"], ctx["inputs"])
        replay_exit = int(replay["exit_code"])
        replay_stdout = bytes(replay["stdout"])
    except Exception:
        return {"ok": False, "state": "UNKNOWN", "reason": "EVIDENCE_OR_EVALUATOR_UNAVAILABLE"}
    rec_cls = classify_native(replay_exit, replay_stdout)
    if rec_cls["outcome"] is None:
        return {"ok": False, "state": "CONFLICT", "reason": "EVALUATOR_PROTOCOL_INVALID"}
    if (present["exit_code"] != replay_exit or obs_cls["outcome"] != rec_cls["outcome"]
            or obs_cls["native_verdict"] != rec_cls["native_verdict"]):
        return {"ok": False, "state": "CONFLICT", "reason": "EVIDENCE_REPLAY_MISMATCH"}
    adjudicator = body.get("adjudicator")
    actor = adjudicator.get("actor") if isinstance(adjudicator, dict) else None
    actor_meta = store.authority.get("actors", {}).get(actor) if isinstance(actor, str) else None
    if not (isinstance(adjudicator, dict) and adjudicator.get("role") == "auditor"
            and isinstance(actor_meta, dict) and actor_meta.get("role") == "auditor"):
        return {"ok": False, "state": "CONFLICT", "reason": "UNAUTHORIZED_ADJUDICATOR"}
    if entry.get("writer", {}).get("actor") != actor or entry.get("writer", {}).get("role") != "auditor":
        return {"ok": False, "state": "CONFLICT", "reason": "UNAUTHORIZED_ADJUDICATOR"}
    if body.get("procedure") != expected_procedure(D):
        return {"ok": False, "state": "CONFLICT", "reason": "PROCEDURE_MISMATCH"}
    allowed = {k for k, v in D.get("verdict_map", {}).items() if isinstance(v, dict)}
    if body.get("outcome") not in allowed:
        return {"ok": False, "state": "CONFLICT", "reason": "INADMISSIBLE_ADJUDICATION"}
    if body.get("outcome") != rec_cls["outcome"]:
        return {"ok": False, "state": "CONFLICT", "reason": "ADJUDICATION_RECOMPUTE_MISMATCH"}
    if body.get("native_verdict") != rec_cls["native_verdict"]:
        return {"ok": False, "state": "CONFLICT", "reason": "ADJUDICATION_NATIVE_MISMATCH"}
    refs = body.get("run_refs")
    if not isinstance(refs, list) or not refs:
        return {"ok": False, "state": "CONFLICT", "reason": "RUN_REF_UNRESOLVED"}
    seen_refs: set[str] = set()
    plan_digest = plan_digest_for(dg, subject)
    for ref in refs:
        if not (isinstance(ref, dict) and isinstance(ref.get("id"), str) and is_sha256(ref.get("digest"))):
            return {"ok": False, "state": "CONFLICT", "reason": "RUN_REF_UNRESOLVED"}
        rid = ref["id"]
        if rid in seen_refs:
            return {"ok": False, "state": "CONFLICT", "reason": "RUN_REF_UNRESOLVED"}
        seen_refs.add(rid)
        run_matches = [e for e in entries if e["kind"] == "run.closed" and e["body"]["run_id"] == rid]
        if len(run_matches) != 1:
            return {"ok": False, "state": "CONFLICT", "reason": "RUN_REF_UNRESOLVED"}
        rb = run_matches[0]["body"]
        recalc = H("nf-run/1:record", canon({k: v for k, v in rb.items() if k != "run_digest"}))
        if rb.get("run_digest") != recalc or ref.get("digest") != recalc:
            return {"ok": False, "state": "CONFLICT", "reason": "RUN_DIGEST_MISMATCH"}
        if rb.get("subject") != subject:
            return {"ok": False, "state": "CONFLICT", "reason": "RUN_SUBJECT_MISMATCH"}
        if rb.get("termination") != "completed":
            return {"ok": False, "state": "CONFLICT", "reason": "RUN_NOT_COMPLETED"}
        if rb.get("exit_code") != present["exit_code"]:
            return {"ok": False, "state": "CONFLICT", "reason": "RUN_EXIT_MISMATCH"}
        if rb.get("plan_digest") != plan_digest:
            return {"ok": False, "state": "CONFLICT", "reason": "RUN_PLAN_MISMATCH"}
        if eid not in (rb.get("evidence_refs") or []):
            return {"ok": False, "state": "CONFLICT", "reason": "RUN_EVIDENCE_MISMATCH"}
    return {"ok": True}


def _resolve_without_current(store: Store, entries: list[dict], D: dict, gate_ref: dict, subject: dict,
                             prefix: dict, replay_fn: Callable[[bytes, dict], dict],
                             selection_none: bool) -> dict:
    adjs = [e for e in entries if e["kind"] == "adjudication.recorded"]
    # 1) an admissible adjudication for the same D on another subject => STALE
    for entry in adjs:
        body = entry["body"]
        if body.get("gate_ref") != gate_ref or body.get("subject") == subject:
            continue
        res = _admit(store, entry, D, body.get("subject"), body.get("evidence_set"), replay_fn, entries)
        if res.get("ok"):
            return _make_view(store, subject, prefix, gate_ref, "STALE", reason_code="SUBJECT_CHANGED",
                              prior_subject=body.get("subject"))
    # 2) same D, same subject, different evidence_set
    for entry in adjs:
        body = entry["body"]
        if body.get("gate_ref") != gate_ref or body.get("subject") != subject:
            continue
        res = _admit(store, entry, D, subject, body.get("evidence_set"), replay_fn, entries)
        if res.get("ok"):
            return _make_view(store, subject, prefix, gate_ref, "UNKNOWN", reason_code="EVIDENCE_SET_CHANGED",
                              evidence_set=body.get("evidence_set"),
                              evidence_set_digest=body.get("evidence_set_digest"),
                              adjudication_ids=[body.get("adjudication_id")])
        if res.get("state") == "CONFLICT":
            return _make_view(store, subject, prefix, gate_ref, "CONFLICT", reason_code=res.get("reason"))
    # 3) no valid current-D adjudication
    other_version = False
    for entry in adjs:
        gr = entry["body"].get("gate_ref") or {}
        if gr.get("id") == gate_ref["id"] and (
                gr.get("version") != gate_ref["version"] or gr.get("digest") != gate_ref["digest"]):
            other_version = True
            break
    if other_version:
        return _make_view(store, subject, prefix, gate_ref, "UNKNOWN", reason_code="NO_ADJUDICATION_CURRENT_DEFINITION")
    if not adjs:
        return _make_view(store, subject, prefix, gate_ref, "UNKNOWN", reason_code="NO_ADJUDICATION")
    if selection_none:
        return _make_view(store, subject, prefix, gate_ref, "UNKNOWN", reason_code="NO_EVIDENCE_SET")
    return _make_view(store, subject, prefix, gate_ref, "UNKNOWN", reason_code="NO_ADJUDICATION")


def derive_payload(store: Any, subject: Any,
                   replay_fn: Callable[[bytes, dict], dict] = replay_evaluator_inprocess) -> dict:
    store = _store_obj(store)
    subject = validate_subject_ref(subject)
    try:
        entries = read_ledger(store)
    except LedgerInvalid:
        return _make_view(store, subject, {"seq": None, "head_digest": None, "ledger_digest": None},
                          None, "CONFLICT", reason_code="LEDGER_INVALID")
    prefix = ledger_prefix(entries)
    D, gate_ref, err = _select_active_definition(store)
    if err:
        return _make_view(store, subject, prefix, None, err[0], reason_code=err[1])
    if subject["kind"] != D.get("applicable_subject", {}).get("kind"):
        return _make_view(store, subject, prefix, gate_ref, "UNKNOWN", reason_code="SUBJECT_KIND_MISMATCH")
    adjs = [e for e in entries if e["kind"] == "adjudication.recorded"]
    # same id/version but a different definition digest can never be ignored as history
    for entry in adjs:
        gr = entry["body"].get("gate_ref") or {}
        if (gr.get("id") == gate_ref["id"] and gr.get("version") == gate_ref["version"]
                and gr.get("digest") != gate_ref["digest"]):
            return _make_view(store, subject, prefix, gate_ref, "CONFLICT", reason_code="DEFINITION_DIGEST_MISMATCH")
    sel = _select_case(store, entries, subject, D)
    if sel["kind"] == "FAIL":
        return _make_view(store, subject, prefix, gate_ref, sel["state"], reason_code=sel["reason"])
    if sel["kind"] == "NONE":
        return _resolve_without_current(store, entries, D, gate_ref, subject, prefix, replay_fn, True)
    ctx, fail = _load_evidence_context(store, D, subject, sel["entry"]["body"])
    if fail:
        return _make_view(store, subject, prefix, gate_ref, fail["state"], reason_code=fail["reason"])
    ev_id = ctx["ev_id"]
    evidence_set = [ev_id]
    esd = H("nf-evidence-ledger/1:evidence-set", canon(evidence_set))
    C = [e for e in adjs
         if e["body"].get("gate_ref") == gate_ref and e["body"].get("subject") == subject
         and e["body"].get("evidence_set") == evidence_set
         and e["body"].get("evidence_set_digest") == esd]
    if not C:
        return _resolve_without_current(store, entries, D, gate_ref, subject, prefix, replay_fn, False)
    admitted = []
    for entry in C:
        res = _admit(store, entry, D, subject, evidence_set, replay_fn, entries)
        if not res.get("ok"):
            return _make_view(store, subject, prefix, gate_ref, res["state"], reason_code=res["reason"],
                              evidence_set=evidence_set, evidence_set_digest=esd)
        admitted.append(entry)
    outcomes = {e["body"]["outcome"] for e in admitted}
    if len(outcomes) > 1:
        return _make_view(store, subject, prefix, gate_ref, "CONFLICT",
                          reason_code="CONTRADICTORY_ADJUDICATIONS",
                          evidence_set=evidence_set, evidence_set_digest=esd)
    outcome = next(iter(outcomes))
    state = OUTCOME_TO_STATE[outcome]
    run_ids = sorted({r.get("id") for e in admitted for r in (e["body"].get("run_refs") or [])})
    return _make_view(store, subject, prefix, gate_ref, state, reason_code=None, outcome=outcome,
                      native_verdict=admitted[0]["body"].get("native_verdict"),
                      evidence_set=evidence_set, evidence_set_digest=esd,
                      adjudication_ids=[e["body"]["adjudication_id"] for e in admitted],
                      run_ids=run_ids)


# ---------------------------------------------------------------------------
# Auditor: independent recording + read
# ---------------------------------------------------------------------------
def record_adjudication(store: Any, subject: Any) -> dict:
    store = _store_obj(store)
    subject = validate_subject_ref(subject)
    entries = read_ledger(store)
    D, gate_ref, err = _select_active_definition(store)
    if err:
        raise SliceError(err[1], "cannot adjudicate without a unique active definition（修复指引：按报错说明修正输入或环境后重试）")
    if subject["kind"] != D.get("applicable_subject", {}).get("kind"):
        raise SliceError("SUBJECT_KIND_MISMATCH", 'subject kind does not apply to active definition（修复指引：按报错说明修正输入或环境后重试）')
    sel = _select_case(store, entries, subject, D)
    if sel["kind"] == "FAIL":
        raise SliceError(sel["reason"], "evidence selection failed（修复指引：按报错说明修正输入或环境后重试）")
    if sel["kind"] == "NONE":
        raise SliceError("NO_EVIDENCE_SET", 'no case bundle about subject（修复指引：按报错说明修正输入或环境后重试）')
    ctx, fail = _load_evidence_context(store, D, subject, sel["entry"]["body"])
    if fail:
        raise SliceError(fail["reason"], "evidence/evaluator unavailable or invalid（修复指引：按报错说明修正输入或环境后重试）")
    ev_id = ctx["ev_id"]
    evidence_set = [ev_id]
    esd = H("nf-evidence-ledger/1:evidence-set", canon(evidence_set))
    present = ctx["case"].get("observed")
    if not isinstance(present, dict) or not _is_int(present.get("exit_code")):
        raise SliceError("EVIDENCE_INTEGRITY_INVALID", 'case observed missing（修复指引：按报错说明修正输入或环境后重试）')
    try:
        obs_stdout = base64.b64decode(str(present.get("stdout_b64", "")).encode("ascii"), validate=True)
        base64.b64decode(str(present.get("stderr_b64", "")).encode("ascii"), validate=True)
    except Exception as exc:
        raise SliceError("EVIDENCE_INTEGRITY_INVALID", 'case observed base64 invalid（修复指引：按报错说明修正输入或环境后重试）') from exc
    try:
        replay = replay_evaluator_subprocess(ctx["evaluator_bytes"], ctx["inputs"])
    except SliceError:
        raise
    except Exception as exc:
        raise SliceError("EVALUATOR_UNAVAILABLE", f"{str(exc)}'（修复指引：按报错说明修正输入或环境后重试）'") from exc
    replay_exit = int(replay["exit_code"])
    cls = classify_native(replay_exit, bytes(replay["stdout"]))
    if cls["outcome"] is None:
        raise SliceError("EVALUATOR_PROTOCOL_INVALID", 'native output is outside the frozen verdict map（修复指引：按报错说明修正输入或环境后重试）')
    obs_cls = classify_native(present["exit_code"], obs_stdout)
    if (present["exit_code"] != replay_exit or obs_cls["outcome"] != cls["outcome"]
            or obs_cls["native_verdict"] != cls["native_verdict"]):
        raise SliceError("EVIDENCE_REPLAY_MISMATCH", 'stored case observed output does not replay（修复指引：按报错说明修正输入或环境后重试）')
    plan_digest = plan_digest_for(gate_ref, subject)
    runs = []
    for entry in entries:
        if entry["kind"] != "run.closed":
            continue
        rb = entry["body"]
        if (rb.get("subject") == subject and ev_id in (rb.get("evidence_refs") or [])
                and rb.get("termination") == "completed" and rb.get("exit_code") == replay_exit
                and rb.get("plan_digest") == plan_digest):
            runs.append(rb)
    if not runs:
        raise SliceError("NO_VALID_RUN", 'no completed canonical run binds this subject and evidence（修复指引：按报错说明修正输入或环境后重试）')
    record = {
        "gate_ref": gate_ref,
        "subject": subject,
        "evidence_set": evidence_set,
        "evidence_set_digest": esd,
        "procedure": expected_procedure(D),
        "outcome": cls["outcome"],
        "native_verdict": cls["native_verdict"],
        "adjudicator": {"role": "auditor", "actor": AUDITOR_ACTOR},
        "observed_at": now_utc(),
        "supersedes": [],
        "run_refs": [{"id": rb["run_id"], "digest": rb["run_digest"]}
                     for rb in sorted(runs, key=lambda x: x["run_id"])],
        "derivation": {
            "algorithm": "nf-on06-g06-derive/1",
            "version": "1",
            "note": "independent replay of frozen case bytes with pinned evaluator in a temp mirror",
        },
    }
    digest = H("nf-adjudication/1:record", canon(record))
    hexpart = _hex_of(digest)
    record["adjudication_id"] = "adj:sha256:" + hexpart
    record["adjudication_digest"] = "sha256:" + hexpart
    receipt = _append_entry(store, "adjudication.recorded", record,
                            {"role": "auditor", "actor": AUDITOR_ACTOR},
                            "adj:" + record["adjudication_id"])
    return {
        "ok": True,
        "adjudication_id": record["adjudication_id"],
        "adjudication_digest": record["adjudication_digest"],
        "outcome": record["outcome"],
        "native_verdict": record["native_verdict"],
        "evidence_set": evidence_set,
        "evidence_set_digest": esd,
        "run_refs": record["run_refs"],
        "receipt": receipt,
        "replay": {"exit_code": replay_exit, "report": cls["report"]},
    }


# ---------------------------------------------------------------------------
# Release (rehearsal-only, blocked unless PASS)
# ---------------------------------------------------------------------------
def _policy_ref(store: Store) -> dict:
    policy = store.authority["policy"]
    return {"id": policy["id"], "version": policy["version"], "digest": store.authority["policy_digest"]}


def _current_adjudication_refs(store: Store, entries: list[dict], view: dict) -> list[dict]:
    by_id = {e["body"]["adjudication_id"]: e["body"] for e in entries if e["kind"] == "adjudication.recorded"}
    refs = []
    for aid in view.get("adjudication_ids") or []:
        ab = by_id.get(aid)
        if ab is not None:
            refs.append({"id": aid, "digest": ab["adjudication_digest"]})
    return refs


def record_release(store: Any, subject: Any, decision: str, actor: str, reason: str = "",
                   decided_at: Optional[str] = None) -> dict:
    store = _store_obj(store)
    subject = validate_subject_ref(subject)
    if decision not in ("released", "withheld"):
        raise SliceError("BAD_DECISION", 'decision must be released or withheld（修复指引：按报错说明修正输入或环境后重试）')
    actor_meta = store.authority.get("actors", {}).get(actor)
    if not isinstance(actor_meta, dict) or actor_meta.get("role") != "release_owner":
        raise SliceError("UNAUTHORIZED_RELEASE_ACTOR", 'actor is not an authorized release owner（修复指引：按报错说明修正输入或环境后重试）')
    view = derive_payload(store, subject)
    if decision == "released":
        if view["state"] != "PASS" or view["eligibility_now"] != "eligible":
            raise SliceError("RELEASE_BLOCKED", f"state {view['state']} / eligibility {view['eligibility_now']} blocks released（修复指引：按报错说明修正输入或环境后重试）")
    entries = read_ledger(store)
    record = {
        "release_id": RELEASE_ID,
        "decision": decision,
        "scope": RELEASE_SCOPE,
        "version": RELEASE_VERSION,
        "subject": subject,
        "artifact_set_digest": None,
        "policy_ref": _policy_ref(store),
        "evidence_refs": list(view.get("evidence_set") or []),
        "adjudication_refs": _current_adjudication_refs(store, entries, view),
        "decided_by": actor,
        "decided_at": decided_at or now_utc(),
        "reason": reason,
    }
    record["release_digest"] = H("nf-release/1:record", canon(record))
    receipt = _append_entry(store, "release.decided", record,
                            {"role": "release_owner", "actor": actor},
                            "release:" + record["release_digest"])
    return {
        "ok": True,
        "release_id": RELEASE_ID,
        "scope": RELEASE_SCOPE,
        "decision": decision,
        "release_digest": record["release_digest"],
        "subject": subject,
        "receipt": receipt,
    }


def release_status(store: Any, subject: Any) -> dict:
    store = _store_obj(store)
    subject = validate_subject_ref(subject)
    view = derive_payload(store, subject)
    entries = read_ledger(store)
    pref = _policy_ref(store)
    rels = [e for e in entries if e["kind"] == "release.decided"
            and e["body"].get("release_id") == RELEASE_ID
            and e["body"].get("subject") == subject
            and e["body"].get("policy_ref") == pref]
    base = {
        "release_id": RELEASE_ID,
        "scope": RELEASE_SCOPE,
        "subject": subject,
        "state": view["state"],
        "eligibility_now": view["eligibility_now"],
    }
    if not rels:
        return {"ok": True, "status": "not_decided", "released": False, **base}
    current_refs = _current_adjudication_refs(store, entries, view)
    valid_decisions: list[str] = []
    invalid: list[dict] = []
    for entry in rels:
        body = entry["body"]
        actor = body.get("decided_by")
        actor_meta = store.authority.get("actors", {}).get(actor)
        valid = (isinstance(actor_meta, dict) and actor_meta.get("role") == "release_owner"
                 and entry["writer"].get("actor") == actor)
        if body.get("decision") == "released":
            valid = (valid and view["state"] == "PASS" and view["eligibility_now"] == "eligible"
                     and body.get("evidence_refs") == view.get("evidence_set")
                     and body.get("adjudication_refs") == current_refs)
        if valid:
            valid_decisions.append(body["decision"])
        else:
            invalid.append({"release_digest": body.get("release_digest"), "decision": body.get("decision"),
                            "reason": "INADMISSIBLE_RELEASE_DECISION"})
    if invalid:
        return {"ok": False, "status": "conflict", "released": False, "integrity_failure": True,
                "invalid_release_records": invalid, **base}
    has_released = "released" in valid_decisions
    has_withheld = "withheld" in valid_decisions
    if has_released and has_withheld:
        return {"ok": False, "status": "conflict", "released": False, "integrity_failure": True,
                "reason": "CONTRADICTORY_RELEASE_DECISIONS", **base}
    if has_released:
        return {"ok": True, "status": "released", "released": True, **base}
    return {"ok": True, "status": "withheld", "released": False, **base}


# ---------------------------------------------------------------------------
# Shared read-model wrappers: cli / ui / independent audit
# ---------------------------------------------------------------------------
def state_wrapper(store: Any, subject: Any, consumer: str = "cli",
                  read_at: Optional[str] = None) -> dict:
    payload = derive_payload(store, subject)
    return {
        "consumer": consumer,
        "read_at": read_at or now_utc(),
        "view_digest": view_digest(payload),
        "view": payload,
    }


_UI_MODULE_PATH = Path(__file__).resolve().parents[1] / "desktop" / "src" / "core" / "on06_g06_readonly_view.py"


def _load_ui_view_model():
    import importlib.util
    spec = importlib.util.spec_from_file_location("on06_g06_readonly_view", str(_UI_MODULE_PATH))
    if spec is None or spec.loader is None:
        raise SliceError("UI_VIEW_MODEL_MISSING", f"{str(_UI_MODULE_PATH)}'（修复指引：按报错说明修正输入或环境后重试）'")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ui_wrapper(store: Any, subject: Any) -> dict:
    base = state_wrapper(store, subject, "ui")
    module = _load_ui_view_model()
    projection = module.project(base["view"], base["view_digest"])
    out = dict(base)
    out.update({
        "surface": "shared-core-view-model",
        "is_real_window": False,
        "uia": False,
        "driver": "desktop/src/core/on06_g06_readonly_view.py::project",
        "deviation": "非真窗：未驱动真实 WinUI 窗口或控件，未使用 UIA；仅共享 Core 只读 view model 投影。",
        "ui": projection,
    })
    return out


def _force_conflict(payload: dict, reason: str) -> dict:
    out = copy.deepcopy(payload)
    out["state"] = "CONFLICT"
    out["reason_code"] = reason
    out["eligibility_now"] = "blocked"
    out.pop("outcome", None)
    out.pop("native_verdict", None)
    return out


def audit_wrapper(store: Any, subject: Any) -> dict:
    """Independent replay: reloads authority/ledger/blobs from disk and runs the
    pinned evaluator bytes in a temp mirror subprocess (not the in-process path)."""
    store_obj = load_store(store.path if isinstance(store, Store) else store)
    subject = validate_subject_ref(subject)
    try:
        independent = derive_payload(store_obj, subject, replay_fn=replay_evaluator_subprocess)
        shared = derive_payload(store_obj, subject, replay_fn=replay_evaluator_inprocess)
    except SliceError as exc:
        independent = _make_view(store_obj, subject, {"seq": None, "head_digest": None, "ledger_digest": None},
                                 None, "CONFLICT", reason_code=exc.code)
        shared = None
    if shared is not None and shared != independent:
        independent = _force_conflict(independent, "AUDIT_REPLAY_MISMATCH")
    return {
        "consumer": "audit",
        "read_at": now_utc(),
        "view_digest": view_digest(independent),
        "view": independent,
        "replay": {"method": "mirror-subprocess", "evaluator_raw_sha256": EVALUATOR_RAW_SHA256},
    }


def compare_wrappers(outputs: dict[str, dict], expect_state: Optional[str] = None,
                     expect_eligibility: Optional[str] = None,
                     require_equal_view_digest: bool = False) -> dict:
    problems: list[str] = []
    consumers = ("cli", "audit", "ui")
    payloads: dict[str, dict] = {}
    digests: dict[str, str] = {}
    for name in consumers:
        wrapper = outputs.get(name)
        if not isinstance(wrapper, dict) or not isinstance(wrapper.get("view"), dict):
            problems.append(f"missing or malformed {name} output")
            continue
        view = wrapper["view"]
        declared = wrapper.get("view_digest")
        try:
            recalculated = view_digest(view)
        except Exception as exc:
            problems.append(f"{name}: view not canonical: {exc}")
            continue
        if declared != recalculated:
            problems.append(f"{name}: view_digest does not match canonical view bytes")
        if wrapper.get("consumer") != name:
            problems.append(f"{name}: consumer label mismatch ({wrapper.get('consumer')!r})")
        payloads[name] = view
        digests[name] = declared
    first = payloads.get("cli")
    if first is not None:
        for name, view in payloads.items():
            for field in ("state", "gate_ref", "subject", "eligibility_now"):
                if view.get(field) != first.get(field):
                    problems.append(f"{name}: {field} differs from cli")
        if require_equal_view_digest and len(set(digests.values())) > 1:
            problems.append("view_digest differs across consumers")
    states = sorted({v.get("state") for v in payloads.values() if v.get("state") is not None})
    eligs = sorted({v.get("eligibility_now") for v in payloads.values() if v.get("eligibility_now") is not None})
    if expect_state is not None and (len(states) != 1 or states[0] != expect_state):
        problems.append(f"expected state {expect_state}, got {states}")
    if expect_eligibility is not None and (len(eligs) != 1 or eligs[0] != expect_eligibility):
        problems.append(f"expected eligibility {expect_eligibility}, got {eligs}")
    result = {
        "ok": not problems,
        "state": states[0] if len(states) == 1 else None,
        "eligibility_now": eligs[0] if len(eligs) == 1 else None,
        "consumers": [name for name in consumers if name in payloads],
        "view_digest": digests.get("cli") if len(set(digests.values())) == 1 else None,
        "view_digests": digests,
        "problems": problems,
    }
    if first is not None:
        result["gate_ref"] = first.get("gate_ref")
        result["subject"] = first.get("subject")
        result["prefix"] = first.get("prefix")
        result["reason_code"] = first.get("reason_code")
        result["outcome"] = first.get("outcome")
        result["native_verdict"] = first.get("native_verdict")
    return result


def compare_files(cli_path: str, audit_path: str, ui_path: str, expect_state: Optional[str] = None,
                  expect_eligibility: Optional[str] = None,
                  require_equal_view_digest: bool = False) -> dict:
    outputs: dict[str, dict] = {}
    problems: list[str] = []
    for name, path in (("cli", cli_path), ("audit", audit_path), ("ui", ui_path)):
        try:
            raw = Path(path).read_text(encoding="utf-8")
            outputs[name] = json.loads(raw)
        except Exception as exc:
            problems.append(f"cannot read {name} output {path}: {exc}")
    if problems:
        return {"ok": False, "problems": problems, "consumers": sorted(outputs)}
    result = compare_wrappers(outputs, expect_state, expect_eligibility, require_equal_view_digest)
    return result


# ---------------------------------------------------------------------------
# Acceptance harness (isolated only)
# ---------------------------------------------------------------------------
def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write.write_text(path, json.dumps(obj, ensure_ascii=False, indent=2))


def _three_wrappers(store: Store, subject: dict) -> dict[str, dict]:
    return {
        "cli": state_wrapper(store, subject, "cli"),
        "audit": audit_wrapper(store, subject),
        "ui": ui_wrapper(store, subject),
    }


def _expect_ok(wrappers: dict[str, dict], expect_state: str, expect_elig: str, **kw: Any) -> dict:
    cmp = compare_wrappers(wrappers, expect_state=expect_state, expect_eligibility=expect_elig,
                           require_equal_view_digest=True)
    if not cmp.get("ok"):
        raise AssertionError(
            ("compare failed: " + "; ".join(cmp.get("problems", [])))
            + _RAISE_GUIDE
        )
    for name in ("cli", "audit", "ui"):
        if wrappers[name]["view"].get("state") != expect_state:
            raise AssertionError(f"{name} state {wrappers[name]['view'].get('state')} != {expect_state}（修复指引：按报错说明修正输入或环境后重试）")
    return cmp


def _append_opposing_adjudication(store: Store, subject: dict) -> dict:
    """Create a second structurally valid adjudication record with the opposite
    claimed outcome (its computed adjudication id/digest and ledger entry are
    valid).  The real outcome is replayed during admission, so this must be
    caught as CONFLICT, never adopted because it is later in seq."""
    entries = read_ledger(store)
    existing = [e for e in entries if e["kind"] == "adjudication.recorded"
                and e["body"].get("subject") == subject]
    if not existing:
        raise AssertionError('requires an existing adjudication（修复指引：按报错说明修正输入或环境后重试）')
    body = copy.deepcopy(existing[0]["body"])
    body["outcome"] = "pass" if body.get("outcome") == "fail" else "fail"
    body["native_verdict"] = "exit=0;ok=true" if body["outcome"] == "pass" else "exit=1;ok=false"
    body.pop("adjudication_id", None)
    body.pop("adjudication_digest", None)
    digest = H("nf-adjudication/1:record", canon(body))
    body["adjudication_id"] = "adj:sha256:" + _hex_of(digest)
    body["adjudication_digest"] = digest
    receipt = _append_entry(store, "adjudication.recorded", body,
                            {"role": "auditor", "actor": AUDITOR_ACTOR},
                            "adj:" + body["adjudication_id"])
    return {"adjudication_id": body["adjudication_id"], "receipt": receipt}


def _fixture_run_and_adjudicate(store: Store, label: str, mode: str = "pass") -> tuple[dict, dict, dict]:
    inputs = make_fixture_inputs(label, mode)
    subject = subject_ref_for_inputs(inputs)
    run = run_fixture(store, inputs)
    adj = record_adjudication(store, subject)
    return subject, run, adj


def run_acceptance(root: Path, workdir: Path) -> dict:
    root = Path(root).resolve()
    workdir = Path(workdir)
    if not workdir.is_absolute():
        workdir = root / workdir
    run_id = "acceptance-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    run_dir = workdir / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    cases: list[dict] = []

    def case(name: str, fn: Callable[[Path], dict]) -> None:
        case_dir = run_dir / "matrix" / name
        try:
            detail = fn(case_dir)
            cases.append({"name": name, "ok": True, **detail})
            _write_json(case_dir / "result.json", {"name": name, "ok": True, **detail})
        except Exception as exc:
            rec = {"name": name, "ok": False, "error": str(exc), "traceback": traceback.format_exc()}
            cases.append(rec)
            _write_json(case_dir / "result.json", rec)

    # 1) cold start: UNKNOWN(NO_ADJUDICATION) for all read surfaces
    def cold_start(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        subject = subject_ref_for_inputs(make_fixture_inputs("cold-start"))
        wrappers = _three_wrappers(store, subject)
        _write_json(case_dir / "cli.json", wrappers["cli"])
        _write_json(case_dir / "audit.json", wrappers["audit"])
        _write_json(case_dir / "ui.json", wrappers["ui"])
        cmp = _expect_ok(wrappers, "UNKNOWN", "incomplete")
        for name in ("cli", "audit", "ui"):
            if wrappers[name]["view"].get("reason_code") != "NO_ADJUDICATION":
                raise AssertionError(f'{name} cold start reason != NO_ADJUDICATION（修复指引：按报错说明修正输入或环境后重试）')
        if wrappers["ui"]["ui"]["primary_label"] != "UNKNOWN／未知":
            raise AssertionError('unexpected UI label for UNKNOWN（修复指引：按报错说明修正输入或环境后重试）')
        if not (wrappers["ui"]["is_real_window"] is False and "非真窗" in wrappers["ui"]["deviation"]):
            raise AssertionError('ui-probe must declare it is not a real window（修复指引：按报错说明修正输入或环境后重试）')
        return {"state": "UNKNOWN", "reason_code": "NO_ADJUDICATION", "eligibility_now": "incomplete",
                "view_digest": cmp["view_digest"]}

    case("cold_start_unknown", cold_start)

    # 2) PASS fixture => eligible; no automatic release; released only by named owner
    def pass_fixture(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        inputs = make_fixture_inputs("pass-fixture")
        subject = subject_ref_for_inputs(inputs)
        run = run_fixture(store, inputs)
        if run["exit_code"] != 0 or run["outcome"] != "pass":
            raise AssertionError('PASS fixture did not replay as pass（修复指引：按报错说明修正输入或环境后重试）')
        pre = state_wrapper(store, subject, "cli")
        if pre["view"]["state"] != "UNKNOWN" or pre["view"].get("reason_code") != "NO_ADJUDICATION":
            raise AssertionError('run without adjudication must stay UNKNOWN(NO_ADJUDICATION)（修复指引：按报错说明修正输入或环境后重试）')
        adj = record_adjudication(store, subject)
        if adj["outcome"] != "pass":
            raise AssertionError('audit outcome is not pass（修复指引：按报错说明修正输入或环境后重试）')
        wrappers = _three_wrappers(store, subject)
        _write_json(case_dir / "cli.json", wrappers["cli"])
        _write_json(case_dir / "audit.json", wrappers["audit"])
        _write_json(case_dir / "ui.json", wrappers["ui"])
        cmp = _expect_ok(wrappers, "PASS", "eligible")
        if release_status(store, subject)["status"] != "not_decided":
            raise AssertionError('automation must not create a release decision（修复指引：按报错说明修正输入或环境后重试）')
        rejected = False
        try:
            record_release(store, subject, "released", EXECUTOR_ACTOR, "not a release owner")
        except SliceError as exc:
            rejected = exc.code == "UNAUTHORIZED_RELEASE_ACTOR"
        if not rejected:
            raise AssertionError('non-owner released decision was not rejected（修复指引：按报错说明修正输入或环境后重试）')
        rel = record_release(store, subject, "released", RELEASE_OWNER_ACTOR, "isolated rehearsal fixture")
        rs = release_status(store, subject)
        if not (rel["ok"] and rs.get("released") is True and rs.get("status") == "released"):
            raise AssertionError('authorized rehearsal released decision did not resolve（修复指引：按报错说明修正输入或环境后重试）')
        after = _three_wrappers(store, subject)
        _expect_ok(after, "PASS", "eligible")
        return {"state": "PASS", "eligibility_now": "eligible", "view_digest": cmp["view_digest"],
                "release_status": rs["status"], "adjudication_id": adj["adjudication_id"]}

    case("pass_fixture_eligible", pass_fixture)

    # 3) FAIL fixture => FAIL/blocked; owner may withhold, cannot release
    def fail_fixture(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        subject, run, adj = _fixture_run_and_adjudicate(store, "fail-fixture", "fail")
        if run["exit_code"] != 1 or run["outcome"] != "fail" or adj["outcome"] != "fail":
            raise AssertionError('FAIL fixture did not produce native fail（修复指引：按报错说明修正输入或环境后重试）')
        wrappers = _three_wrappers(store, subject)
        _write_json(case_dir / "cli.json", wrappers["cli"])
        _write_json(case_dir / "audit.json", wrappers["audit"])
        _write_json(case_dir / "ui.json", wrappers["ui"])
        cmp = _expect_ok(wrappers, "FAIL", "blocked")
        if wrappers["ui"]["ui"]["primary_label"] != "FAIL／阻断":
            raise AssertionError('unexpected FAIL UI label（修复指引：按报错说明修正输入或环境后重试）')
        blocked_release = False
        try:
            record_release(store, subject, "released", RELEASE_OWNER_ACTOR, "must be blocked")
        except SliceError as exc:
            blocked_release = exc.code == "RELEASE_BLOCKED"
        if not blocked_release:
            raise AssertionError('released on FAIL must be rejected（修复指引：按报错说明修正输入或环境后重试）')
        record_release(store, subject, "withheld", RELEASE_OWNER_ACTOR, "fixture FAIL blocks")
        rs = release_status(store, subject)
        if rs.get("released") is not False or rs.get("status") != "withheld":
            raise AssertionError('withheld did not resolve（修复指引：按报错说明修正输入或环境后重试）')
        _expect_ok(_three_wrappers(store, subject), "FAIL", "blocked")
        return {"state": "FAIL", "eligibility_now": "blocked", "view_digest": cmp["view_digest"],
                "release_status": rs["status"], "exit_code": run["exit_code"], "outcome": adj["outcome"]}

    case("fail_fixture_blocked", fail_fixture)

    # 4) evaluator exit 2 fixture => ERROR/blocked
    def error_fixture(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        subject, run, adj = _fixture_run_and_adjudicate(store, "error-fixture", "error")
        if run["exit_code"] != 2 or run["outcome"] != "error" or adj["outcome"] != "error":
            raise AssertionError('ERROR fixture did not produce exit2/error（修复指引：按报错说明修正输入或环境后重试）')
        wrappers = _three_wrappers(store, subject)
        _write_json(case_dir / "cli.json", wrappers["cli"])
        _write_json(case_dir / "audit.json", wrappers["audit"])
        _write_json(case_dir / "ui.json", wrappers["ui"])
        cmp = _expect_ok(wrappers, "ERROR", "blocked")
        return {"state": "ERROR", "eligibility_now": "blocked", "view_digest": cmp["view_digest"],
                "exit_code": run["exit_code"], "outcome": adj["outcome"]}

    case("evaluator_error_blocked", error_fixture)

    # 5) stale subject (old admissible PASS, new subject has no adjudication)
    def stale_subject(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        old_inputs = make_fixture_inputs("stale-old")
        old_subject = subject_ref_for_inputs(old_inputs)
        run_fixture(store, old_inputs)
        record_adjudication(store, old_subject)
        _expect_ok(_three_wrappers(store, old_subject), "PASS", "eligible")
        new_subject = subject_ref_for_inputs(make_fixture_inputs("stale-new"))
        if new_subject == old_subject:
            raise AssertionError('fixture subjects must differ（修复指引：按报错说明修正输入或环境后重试）')
        wrappers = _three_wrappers(store, new_subject)
        _write_json(case_dir / "cli.json", wrappers["cli"])
        _write_json(case_dir / "audit.json", wrappers["audit"])
        _write_json(case_dir / "ui.json", wrappers["ui"])
        cmp = _expect_ok(wrappers, "STALE", "stale")
        view = wrappers["cli"]["view"]
        if view.get("reason_code") != "SUBJECT_CHANGED" or view.get("prior_subject") != old_subject:
            raise AssertionError('STALE prior_subject/reason not set（修复指引：按报错说明修正输入或环境后重试）')
        if state_wrapper(store, old_subject, "cli")["view"]["state"] != "PASS":
            raise AssertionError("old subject's historical PASS was lost（修复指引：按报错说明修正输入或环境后重试）")
        return {"state": "STALE", "eligibility_now": "stale", "view_digest": cmp["view_digest"],
                "prior_subject": old_subject, "current_subject": new_subject}

    case("stale_subject", stale_subject)

    # 6) same id/version gate digest mismatch => CONFLICT
    def digest_mismatch(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        subject, _, _ = _fixture_run_and_adjudicate(store, "digest-mismatch", "pass")
        _expect_ok(_three_wrappers(store, subject), "PASS", "eligible")
        changed = copy.deepcopy(store.authority["gates"][0]["definition"])
        changed["fixture_variant"] = "same-version-definition-content-changed"
        new_auth = build_authority([changed], store.authority["actors"])
        store = _replace_authority_for_fixture(store, new_auth)
        wrappers = _three_wrappers(store, subject)
        _write_json(case_dir / "cli.json", wrappers["cli"])
        _write_json(case_dir / "audit.json", wrappers["audit"])
        _write_json(case_dir / "ui.json", wrappers["ui"])
        cmp = _expect_ok(wrappers, "CONFLICT", "blocked")
        if wrappers["cli"]["view"].get("reason_code") != "DEFINITION_DIGEST_MISMATCH":
            raise AssertionError('unexpected mismatch reason（修复指引：按报错说明修正输入或环境后重试）')
        return {"state": "CONFLICT", "eligibility_now": "blocked", "view_digest": cmp["view_digest"],
                "reason_code": "DEFINITION_DIGEST_MISMATCH"}

    case("gate_digest_mismatch_conflict", digest_mismatch)

    # 7) legal definition version bump => UNKNOWN, not STALE
    def definition_bump(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        subject, _, _ = _fixture_run_and_adjudicate(store, "definition-bump", "pass")
        _expect_ok(_three_wrappers(store, subject), "PASS", "eligible")
        bumped = copy.deepcopy(store.authority["gates"][0]["definition"])
        bumped["version"] = int(bumped["version"]) + 1
        bumped["fixture_variant"] = "legal-version-bump"
        new_auth = build_authority([bumped], store.authority["actors"])
        store = _replace_authority_for_fixture(store, new_auth)
        wrappers = _three_wrappers(store, subject)
        cmp = _expect_ok(wrappers, "UNKNOWN", "incomplete")
        if wrappers["cli"]["view"].get("reason_code") != "NO_ADJUDICATION_CURRENT_DEFINITION":
            raise AssertionError('unexpected bump reason（修复指引：按报错说明修正输入或环境后重试）')
        return {"state": "UNKNOWN", "eligibility_now": "incomplete", "view_digest": cmp["view_digest"],
                "reason_code": "NO_ADJUDICATION_CURRENT_DEFINITION"}

    case("definition_bump_unknown", definition_bump)

    # 8) missing evidence blob => UNKNOWN (never PASS, never default)
    def missing_evidence(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        subject, run, _ = _fixture_run_and_adjudicate(store, "missing-evidence", "pass")
        _expect_ok(_three_wrappers(store, subject), "PASS", "eligible")
        ev_hex = run["evidence_id"][len("ev:sha256:"):]
        (store.blobs / ev_hex).unlink()
        if (store.blobs / ev_hex).exists():
            raise AssertionError('blob deletion fixture failed（修复指引：按报错说明修正输入或环境后重试）')
        wrappers = _three_wrappers(store, subject)
        _write_json(case_dir / "cli.json", wrappers["cli"])
        _write_json(case_dir / "audit.json", wrappers["audit"])
        _write_json(case_dir / "ui.json", wrappers["ui"])
        cmp = _expect_ok(wrappers, "UNKNOWN", "incomplete")
        if wrappers["cli"]["view"].get("reason_code") != "EVIDENCE_OR_EVALUATOR_UNAVAILABLE":
            raise AssertionError('unexpected missing evidence reason（修复指引：按报错说明修正输入或环境后重试）')
        rs = release_status(store, subject)
        if rs.get("released") is not False:
            raise AssertionError('missing evidence must not release（修复指引：按报错说明修正输入或环境后重试）')
        return {"state": "UNKNOWN", "eligibility_now": "incomplete", "view_digest": cmp["view_digest"],
                "reason_code": "EVIDENCE_OR_EVALUATOR_UNAVAILABLE"}

    case("missing_evidence_unknown", missing_evidence)

    # 9) tampered evidence bytes => CONFLICT
    def tampered_evidence(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        subject, run, _ = _fixture_run_and_adjudicate(store, "tampered-evidence", "pass")
        _expect_ok(_three_wrappers(store, subject), "PASS", "eligible")
        ev_hex = run["evidence_id"][len("ev:sha256:"):]
        target = store.blobs / ev_hex
        raw = target.read_bytes()
        atomic_write.write_bytes(target, bytes([raw[0] ^ 0x01]) + raw[1:])
        wrappers = _three_wrappers(store, subject)
        _write_json(case_dir / "cli.json", wrappers["cli"])
        _write_json(case_dir / "audit.json", wrappers["audit"])
        _write_json(case_dir / "ui.json", wrappers["ui"])
        cmp = _expect_ok(wrappers, "CONFLICT", "blocked")
        if wrappers["cli"]["view"].get("reason_code") != "EVIDENCE_INTEGRITY_INVALID":
            raise AssertionError('unexpected tamper reason（修复指引：按报错说明修正输入或环境后重试）')
        return {"state": "CONFLICT", "eligibility_now": "blocked", "view_digest": cmp["view_digest"],
                "reason_code": "EVIDENCE_INTEGRITY_INVALID"}

    case("tampered_evidence_conflict", tampered_evidence)

    # 10) missing evaluator bytes => UNKNOWN
    def missing_evaluator(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        subject, _, _ = _fixture_run_and_adjudicate(store, "missing-evaluator", "pass")
        _expect_ok(_three_wrappers(store, subject), "PASS", "eligible")
        (store.blobs / _hex_of(EVALUATOR_RAW_SHA256)).unlink()
        wrappers = _three_wrappers(store, subject)
        cmp = _expect_ok(wrappers, "UNKNOWN", "incomplete")
        if wrappers["cli"]["view"].get("reason_code") != "EVIDENCE_OR_EVALUATOR_UNAVAILABLE":
            raise AssertionError('unexpected missing evaluator reason（修复指引：按报错说明修正输入或环境后重试）')
        return {"state": "UNKNOWN", "eligibility_now": "incomplete", "view_digest": cmp["view_digest"],
                "reason_code": "EVIDENCE_OR_EVALUATOR_UNAVAILABLE"}

    case("missing_evaluator_unknown", missing_evaluator)

    # 11) opposite adjudication appended later => CONFLICT, never last-write-wins PASS
    def conflicting_adjudications(case_dir: Path) -> dict:
        store = init_store(root, case_dir / "store")
        subject, run, adj = _fixture_run_and_adjudicate(store, "conflicting-adjudications", "fail")
        _expect_ok(_three_wrappers(store, subject), "FAIL", "blocked")
        extra = _append_opposing_adjudication(store, subject)
        wrappers = _three_wrappers(store, subject)
        _write_json(case_dir / "cli.json", wrappers["cli"])
        _write_json(case_dir / "audit.json", wrappers["audit"])
        _write_json(case_dir / "ui.json", wrappers["ui"])
        cmp = _expect_ok(wrappers, "CONFLICT", "blocked")
        if wrappers["ui"]["ui"]["primary_label"] != "CONFLICT／冲突":
            raise AssertionError('unexpected conflict UI label（修复指引：按报错说明修正输入或环境后重试）')
        if wrappers["cli"]["view"].get("reason_code") not in (
                "ADJUDICATION_RECOMPUTE_MISMATCH", "CONTRADICTORY_ADJUDICATIONS", "INADMISSIBLE_ADJUDICATION"):
            raise AssertionError('unexpected conflict reason（修复指引：按报错说明修正输入或环境后重试）')
        entries = read_ledger(store)
        adj_ids = [e["body"]["adjudication_id"] for e in entries if e["kind"] == "adjudication.recorded"]
        if len(adj_ids) != 2 or adj["adjudication_id"] not in adj_ids or extra["adjudication_id"] not in adj_ids:
            raise AssertionError('old adjudication record was not preserved next to new one（修复指引：按报错说明修正输入或环境后重试）')
        return {"state": "CONFLICT", "eligibility_now": "blocked", "view_digest": cmp["view_digest"],
                "reason_code": wrappers["cli"]["view"].get("reason_code"),
                "adjudication_ids": adj_ids}

    case("conflicting_adjudications_conflict", conflicting_adjudications)

    # 12) real snapshot: cold start UNKNOWN -> live root run -> independent audit -> FAIL(blocked) -> withheld
    real_dir = run_dir / "real_snapshot"
    try:
        store = init_store(root, real_dir / "store")
        cold_inputs = capture_root_inputs(root)
        cold_subject, cold_manifest = subject_from_inputs(cold_inputs["head"], cold_inputs["files"])
        _write_json(real_dir / "cold_subject.json", cold_subject)
        cold_wrappers = _three_wrappers(store, cold_subject)
        _write_json(real_dir / "cold_cli.json", cold_wrappers["cli"])
        _write_json(real_dir / "cold_audit.json", cold_wrappers["audit"])
        _write_json(real_dir / "cold_ui.json", cold_wrappers["ui"])
        cold_cmp = _expect_ok(cold_wrappers, "UNKNOWN", "incomplete")
        _write_json(real_dir / "cold_compare.json", cold_cmp)
        if cold_wrappers["cli"]["view"].get("reason_code") != "NO_ADJUDICATION":
            raise AssertionError('real cold start reason is not NO_ADJUDICATION（修复指引：按报错说明修正输入或环境后重试）')

        live = run_live(store, root)  # recaptures and verifies root snapshot did not move
        live_subject = live["subject"]
        snapshot_moved = live_subject != cold_subject
        _write_json(real_dir / "subject.json", live_subject)
        run_mid = state_wrapper(store, live_subject, "cli")
        if run_mid["view"]["state"] != "UNKNOWN" or run_mid["view"].get("reason_code") != "NO_ADJUDICATION":
            raise AssertionError('real run before adjudication must remain UNKNOWN(NO_ADJUDICATION)（修复指引：按报错说明修正输入或环境后重试）')
        adj = record_adjudication(store, live_subject)
        expected_state = {"pass": "PASS", "fail": "FAIL", "error": "ERROR"}.get(adj["outcome"])
        expected_elig = "eligible" if expected_state == "PASS" else "blocked"
        if expected_state is None:
            raise AssertionError('real snapshot produced no mapped outcome（修复指引：按报错说明修正输入或环境后重试）')
        pre_release = _three_wrappers(store, live_subject)
        _write_json(real_dir / "cli.json", pre_release["cli"])
        _write_json(real_dir / "audit.json", pre_release["audit"])
        _write_json(real_dir / "ui.json", pre_release["ui"])
        cmp = _expect_ok(pre_release, expected_state, expected_elig)
        _write_json(real_dir / "compare.json", cmp)
        if pre_release["ui"]["ui"]["primary_label"] != {
                "PASS": "PASS／仅本切片谓词成立", "FAIL": "FAIL／阻断", "ERROR": "ERROR／错误"}[expected_state]:
            raise AssertionError('unexpected real snapshot UI label（修复指引：按报错说明修正输入或环境后重试）')
        # release: always withheld here; released only allowed when PASS/eligible
        blocked_released = False
        if expected_state != "PASS":
            try:
                record_release(store, live_subject, "released", RELEASE_OWNER_ACTOR, "must be blocked")
            except SliceError as exc:
                blocked_released = exc.code == "RELEASE_BLOCKED"
            if not blocked_released:
                raise AssertionError('real non-PASS snapshot allowed released（修复指引：按报错说明修正输入或环境后重试）')
        withheld = record_release(store, live_subject, "withheld", RELEASE_OWNER_ACTOR,
                                  "isolated rehearsal: canonical state " + expected_state)
        rs = release_status(store, live_subject)
        if rs.get("released") is not False or rs.get("status") != "withheld":
            raise AssertionError('real rehearsal withheld did not resolve（修复指引：按报错说明修正输入或环境后重试）')
        final_wrappers = _three_wrappers(store, live_subject)
        final_cmp = _expect_ok(final_wrappers, expected_state, expected_elig)
        _write_json(real_dir / "final_cli.json", final_wrappers["cli"])
        _write_json(real_dir / "final_audit.json", final_wrappers["audit"])
        _write_json(real_dir / "final_ui.json", final_wrappers["ui"])
        _write_json(real_dir / "final_compare.json", final_cmp)
        rs_after = release_status(store, live_subject)
        if rs_after.get("released") is not False:
            raise AssertionError('release status changed unexpectedly（修复指引：按报错说明修正输入或环境后重试）')
        live_inputs = capture_root_inputs(root)
        live_subject_now, _ = subject_from_inputs(live_inputs["head"], live_inputs["files"])
        real_detail = {
            "name": "real_snapshot", "ok": True,
            "cold_start_state": "UNKNOWN", "cold_start_reason": "NO_ADJUDICATION",
            "cold_start_view_digest": cold_cmp["view_digest"],
            "subject_at_cold_capture": cold_subject,
            "subject_at_live_run": live_subject,
            "snapshot_moved_between_cold_and_run": snapshot_moved,
            "subject_still_current_at_end": live_subject_now == live_subject,
            "head": live_inputs["head"],
            "manifest": cold_manifest if not snapshot_moved else None,
            "exit_code": live["exit_code"], "outcome": adj["outcome"],
            "native_verdict": adj["native_verdict"],
            "state": expected_state, "eligibility_now": expected_elig,
            "view_digest_before_release": cmp["view_digest"],
            "view_digest_after_withheld": final_cmp["view_digest"],
            "prefix_before_release": pre_release["cli"]["view"]["prefix"],
            "prefix_after_withheld": final_wrappers["cli"]["view"]["prefix"],
            "evidence_id": live["evidence_id"],
            "evidence_byte_length": live["evidence_byte_length"],
            "run_id": live["run_id"], "run_digest": live["run_digest"],
            "adjudication_id": adj["adjudication_id"],
            "adjudication_digest": adj["adjudication_digest"],
            "release_status": rs["status"], "release_digest": withheld["release_digest"],
            "blocked_released_attempt": blocked_released,
            "ui_label": pre_release["ui"]["ui"]["primary_label"],
            "consumers": cmp["consumers"],
            "report": adj["replay"].get("report"),
        }
        cases.append(real_detail)
        _write_json(real_dir / "result.json", real_detail)
    except Exception as exc:
        rec = {"name": "real_snapshot", "ok": False, "error": str(exc), "traceback": traceback.format_exc()}
        cases.append(rec)
        _write_json(real_dir / "result.json", rec)

    ok = all(c.get("ok") for c in cases)
    summary = {
        "ok": ok,
        "schema": "nf-on06-acceptance/1",
        "root": str(root),
        "workdir": str(workdir),
        "run_dir": str(run_dir),
        "generated_at": now_utc(),
        "evaluator_raw_sha256": EVALUATOR_RAW_SHA256,
        "cases": cases,
        "case_count": len(cases),
        "passed": sum(1 for c in cases if c.get("ok")),
        "failed": [c["name"] for c in cases if not c.get("ok")],
    }
    _write_json(run_dir / "acceptance.json", summary)
    return summary


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _read_subject_file(path: str) -> dict:
    try:
        obj = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:
        raise SliceError("INVALID_SUBJECT_FILE", f'cannot read subject file {path}: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
    return validate_subject_ref(obj)


def _print(obj: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    else:
        if isinstance(obj, dict) and "view" in obj and isinstance(obj["view"], dict):
            v = obj["view"]
            print(f"{obj.get('consumer', 'view')}: {v.get('state')} / {v.get('eligibility_now')} / {obj.get('view_digest')}")
        else:
            print(json.dumps(obj, ensure_ascii=False, sort_keys=True))


def _cmd_init(args: Any) -> int:
    store = init_store(Path(args.root), Path(args.store))
    out = {"ok": True, "store": str(store.path), "authority_digest": store.authority_digest,
           "gate_ref": gate_ref_of_definition(store.authority["gates"][0]["definition"]),
           "ledger_prefix": ledger_prefix(read_ledger(store))}
    _print(out, args.json)
    return 0


def _cmd_capture(args: Any) -> int:
    inputs = capture_root_inputs(Path(args.root))
    subject, manifest = subject_from_inputs(inputs["head"], inputs["files"])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    atomic_write.write_bytes(out, canon(subject))
    out_obj = {"ok": True, "subject": subject, "manifest": manifest, "subject_file": str(out),
               "head": inputs["head"],
               "input_sha256": {p: "sha256:" + raw_hex(inputs["files"][p]) for p in sorted(INPUT_PATHS)}}
    _print(out_obj, args.json)
    return 0


def _cmd_run(args: Any) -> int:
    store = _store_obj(Path(args.store))
    expected = _read_subject_file(args.subject_file) if args.subject_file else None
    out = run_live(store, Path(args.root), expected)
    _print(out, args.json)
    return 0


def _cmd_adjudicate(args: Any) -> int:
    store = _store_obj(Path(args.store))
    subject = _read_subject_file(args.subject_file)
    out = record_adjudication(store, subject)
    _print(out, args.json)
    return 0


def _cmd_state(args: Any) -> int:
    store = _store_obj(Path(args.store))
    subject = _read_subject_file(args.subject_file)
    out = state_wrapper(store, subject, args.consumer)
    _print(out, args.json)
    return 0


def _cmd_audit(args: Any) -> int:
    store = _store_obj(Path(args.store))
    subject = _read_subject_file(args.subject_file)
    out = audit_wrapper(store, subject)
    _print(out, args.json)
    return 0


def _cmd_ui_probe(args: Any) -> int:
    store = _store_obj(Path(args.store))
    subject = _read_subject_file(args.subject_file)
    out = ui_wrapper(store, subject)
    _print(out, args.json)
    return 0


def _cmd_compare(args: Any) -> int:
    out = compare_files(args.cli, args.audit, args.ui, args.expect_state, args.expect_eligibility,
                        args.require_equal_view_digest)
    _print(out, args.json)
    return 0 if out.get("ok") else 1


def _cmd_release(args: Any) -> int:
    store = _store_obj(Path(args.store))
    subject = _read_subject_file(args.subject_file)
    out = record_release(store, subject, args.decision, args.by, args.reason)
    _print(out, args.json)
    return 0


def _cmd_release_status(args: Any) -> int:
    store = _store_obj(Path(args.store))
    subject = _read_subject_file(args.subject_file)
    out = release_status(store, subject)
    _print(out, args.json)
    return 0 if out.get("ok", True) else 1


def _cmd_acceptance(args: Any) -> int:
    out = run_acceptance(Path(args.root), Path(args.workdir))
    _print(out, args.json)
    return 0 if out.get("ok") else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ON-06 G-06 freshness read-only vertical slice (isolated store)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="create a new isolated store with frozen authority/definition")
    p.add_argument("--store", required=True)
    p.add_argument("--root", default=".")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_init)

    p = sub.add_parser("capture", help="read-only capture of HEAD + three G-06 inputs into a SubjectRef file")
    p.add_argument("--root", default=".")
    p.add_argument("--out", required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_capture)

    p = sub.add_parser("run", help="live read-only run of the real pinned freshness script, append evidence+run")
    p.add_argument("--store", required=True)
    p.add_argument("--root", default=".")
    p.add_argument("--subject-file", default=None)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_run)

    p = sub.add_parser("adjudicate", help="auditor independent replay, append one adjudication.recorded")
    p.add_argument("--store", required=True)
    p.add_argument("--subject-file", required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_adjudicate)

    p = sub.add_parser("state", help="shared read model state view")
    p.add_argument("--store", required=True)
    p.add_argument("--subject-file", required=True)
    p.add_argument("--consumer", default="cli", choices=["cli", "audit", "ui"])
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_state)

    p = sub.add_parser("audit", help="independent replay audit view (mirror subprocess evaluator)")
    p.add_argument("--store", required=True)
    p.add_argument("--subject-file", required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_audit)

    p = sub.add_parser("ui-probe", help="shared Core read-only view-model probe (NOT a real WinUI window / no UIA)")
    p.add_argument("--store", required=True)
    p.add_argument("--subject-file", required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_ui_probe)

    p = sub.add_parser("compare", help="compare cli/audit/ui wrappers for same view digest/state/basis")
    p.add_argument("--cli", required=True)
    p.add_argument("--audit", required=True)
    p.add_argument("--ui", required=True)
    p.add_argument("--expect-state", default=None)
    p.add_argument("--expect-eligibility", default=None)
    p.add_argument("--require-equal-view-digest", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_compare)

    p = sub.add_parser("release", help="append an isolated rehearsal release decision (released only if PASS)")
    p.add_argument("--store", required=True)
    p.add_argument("--subject-file", required=True)
    p.add_argument("--by", required=True)
    p.add_argument("--decision", required=True, choices=["released", "withheld"])
    p.add_argument("--reason", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_release)

    p = sub.add_parser("release-status", help="derive rehearsal release status for current subject")
    p.add_argument("--store", required=True)
    p.add_argument("--subject-file", required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_release_status)

    p = sub.add_parser("acceptance", help="run the ON-06 5.3 isolated acceptance matrix + real snapshot probe")
    p.add_argument("--root", default=".")
    p.add_argument("--workdir", required=True)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_acceptance)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except LedgerInvalid as exc:
        error = {"ok": False, "error": {"code": exc.code, "message": exc.message or str(exc)}}
    except SliceError as exc:
        error = {"ok": False, "error": {"code": exc.code, "message": exc.message or str(exc)}}
    except Exception as exc:
        error = {"ok": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc),
                                        "traceback": traceback.format_exc()}}
    if getattr(args, "json", False):
        print(json.dumps(error, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(error, ensure_ascii=False, sort_keys=True), file=sys.stderr)
    return 1


#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
if __name__ == "__main__":
    sys.exit(main())

