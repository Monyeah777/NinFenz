"""Project a verified plugin sandbox result into an nf-asset/2 candidate.

This never routes or accepts the asset: the ledger stores it in the candidate
partition and review remains an explicit human step. The candidate identity and
provenance come only from the verified sandbox record and the declared port contract.
"""
from __future__ import annotations

from typing import Any

from .canonical import canonical_bytes, sha256_hex
from .plugin_port_provider import contract_gate

RUN_SCHEMA = "nf-plugin-sandbox-run/1"


def candidate_from_record(manifest: Any, record: Any, contract: str, *, at: str | None = None) -> dict:
    """Build a candidate asset from an ok sandbox run record for a declared contract."""
    gate = contract_gate(manifest, contract)
    if not gate.get("ok"):
        raise ValueError("port contract gate: %s" % gate.get("message"))
    from .plugin_sandbox import verify_record  # local import to avoid a module cycle
    if not isinstance(record, dict) or record.get("schema") != RUN_SCHEMA:
        raise ValueError("record is not nf-plugin-sandbox-run/1")
    checked = verify_record(record)
    if not checked.get("ok"):
        raise ValueError("invalid sandbox record: " + "; ".join(checked.get("issues") or []))
    if record.get("status") != "ok":
        raise ValueError("only ok sandbox records can become assets")
    result_digest = record.get("result_digest")
    if not isinstance(result_digest, str) or len(result_digest) != 64:
        raise ValueError("ok record needs a 64-hex result_digest")
    provider = gate["provider"]
    result_bytes = canonical_bytes(record.get("result"))
    seed = sha256_hex(canonical_bytes({"provider_id": provider["id"], "contract": contract, "record_digest": record.get("record_digest")}))
    asset_id = "a_plug-" + seed[:12]
    ts = at or record.get("at") or ""
    name = (manifest.get("name") if isinstance(manifest, dict) else None) or provider["id"]
    return {
        "schema": "nf-asset/2",
        "id": asset_id,
        "kind": "structured",
        "name": "%s %s result" % (name, contract),
        "digest": result_digest,
        "size": len(result_bytes),
        "revision": 1,
        "status": "candidate",
        "tags": ["plugin-reentry", provider["id"]],
        "source": {"kind": "capture", "ref": "plugin:%s:%s" % (provider["id"], contract)},
        "interfaces": {"provides": [{"port": "out", "contract": contract, "required": True, "cardinality": "one"}], "requires": []},
        "provenance": {
            "source_digest": result_digest,
            "source_anchor": "plugin:%s:run:%s" % (provider["id"], record.get("run_id")),
            "extractor": "plugin-sandbox-result-v1",
            "captured_at": ts,
            "derived_from": {
                "provider_id": provider["id"],
                "plugin_bundle_digest": provider["digest"],
                "contract": contract,
                "sandbox_record_digest": record.get("record_digest"),
                "run_id": record.get("run_id"),
                "input_digest": record.get("input_digest"),
                "result_digest": result_digest,
                "outputs": record.get("outputs") or [],
            },
        },
        "created_at": ts,
        "updated_at": ts,
    }
