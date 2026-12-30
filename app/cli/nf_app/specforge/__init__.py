"""SpecForge: read-only proposal review, then one explicit human-bound render."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from .. import core, schemas
from ..canonical import canonical_bytes, digest, loads_strict, sha256_hex
from . import astra, corpus, mapping

_ARTIFACTS = {"proposal.json", "graph.nfg.json", "spec.nfspec.json", "plan.nfplan.json",
              "inputs.json", "order.json", "result.meta.json", "provenance.json",
              "validation.json", "explanation.json", "result.md"}


def _prepare(root, sources, limit):
    if type(limit) is not int or not 1 <= limit <= 922_000:
        raise ValueError("budget: set an estimated input limit within 1..922000")
    catalog = mapping.catalog()
    overhead = astra.estimate(astra.request_for(catalog, []))
    manifest, chunks = corpus.index(root, sources, (limit - overhead) * 3)
    request = astra.request_for(catalog, chunks)
    astra.budget(request, limit, None)
    return catalog, manifest, chunks, request


def _assess(prepared, limit, body, usage, origin):
    catalog, manifest, chunks, request = prepared
    if origin not in ("offline", "adapter", astra.MODEL) or (origin == "offline" and usage is not None):
        raise ValueError("origin: regenerate the review with a supported adapter or offline response")
    anchors = mapping.evidence_for(body, chunks, manifest)
    if body["conflicts"]:
        state = "conflict"
    elif body["unsupported"] or body["open_questions"]:
        state = "missing_evidence"
    else:
        state = "pending_confirmation"
    proposal = {"schema": "nf-plan-proposal/1", "state": state, "origin": origin,
                "sources": manifest, "catalog": catalog, "request_digest": digest(request),
                "budget": astra.budget(request, limit, usage), "candidate": body,
                "anchors": anchors, "anchor_unit": "unicode_code_points_0_based_end_exclusive"}
    proposal["proposal_digest"] = digest(proposal)
    projection = None
    if state == "pending_confirmation":
        projection = mapping.project(body, catalog, proposal["proposal_digest"])
    return proposal, projection


def review(root: Path, sources: dict[str, str], *, response: dict | None = None,
           adapter: astra.Adapter | None = None, input_limit: int = 64_000) -> dict:
    """Offline unless an adapter is explicitly supplied. Edits require reviewing a new response."""
    if (response is None) == (adapter is None):
        raise ValueError("supply one offline response or explicitly select an adapter")
    prepared = _prepare(root, sources, input_limit)
    usage, origin = None, "offline"
    if adapter is not None:
        response, usage = adapter(loads_strict(canonical_bytes(prepared[-1])))
        origin = astra.MODEL if adapter is astra.astra else "adapter"
    return _assess(prepared, input_limit, loads_strict(canonical_bytes(response)), usage, origin)[0]


def _recheck(root, proposal, confirmed):
    if not isinstance(proposal, dict) or proposal.get("schema") != "nf-plan-proposal/1":
        raise ValueError("review a PlanProposal before confirmation")
    if proposal.get("state") != "pending_confirmation":
        raise ValueError("resolve conflicts, missing evidence and open questions, then review again")
    if not confirmed or confirmed != proposal.get("proposal_digest") or confirmed != digest(
            {k: v for k, v in proposal.items() if k != "proposal_digest"}):
        raise ValueError("confirmation digest mismatch: review the exact candidate version again")
    try:
        sources = {s["id"]: s["path"] for s in proposal["sources"]}
        limit = proposal["budget"]["input_limit"]
        prepared = _prepare(root, sources, limit)
        fresh, projection = _assess(prepared, limit, proposal["candidate"],
                                    proposal["budget"]["usage"], proposal["origin"])
    except (KeyError, TypeError, AttributeError):
        raise ValueError("invalid proposal structure: regenerate the review") from None
    if fresh != proposal or projection is None:
        raise ValueError("stale sources, evidence or candidate: review and confirm the new digest")
    return projection


def _render(graph, spec, proposal, approval):
    plan = core.call_ok("graph-compile", {"graph": graph, "spec": spec})
    if plan.get("schema") != "nf-assembly-plan/2" or schemas.validate("nf-assembly-plan", plan):
        raise ValueError("graph-compile: require a valid plan/2, check core version")
    body = proposal["candidate"]
    anchor_keys = {row["slot"]: f"inputs[{i}]" for i, row in enumerate(body["inputs"])}
    inputs = {slot: proposal["anchors"][key][0]["quote"] for slot, key in anchor_keys.items()}
    # A draft order supplies context for nf-provenance. No release or gate approval.
    order = core.call_ok("order-new", {
        "id": "po_sf-" + approval["proposal_digest"][:20], "title": spec["title"],
        "at": approval["at"], "actor": approval["by"], "delivery_form": "longform",
        "patch": {"inputs": [{"slot": slot, "kind": "text", "uri": None,
                              "digest": sha256_hex(text.encode())} for slot, text in inputs.items()],
                  "gates": [{"id": gate["id"], "mode": "block"} for gate in body["gates"]]},
    })["order"]
    result = core.call_ok("assemble", {"plan": plan, "spec": spec, "inputs": inputs,
                                       "order": order, "with_provenance": True})
    markdown, provenance = result["markdown"], result["provenance"]
    validation = mapping.check_report("validate", {"markdown": markdown, "spec": spec,
                                                    "plan": plan, "level": "L1"})
    explanation = mapping.check_report("assemble-explain-check", {
        "plan": plan, "order": order, "artifact": markdown, "provenance": provenance})
    fragments = provenance["fragments"]
    slots = [s["id"] for s in spec["slots"]]
    if result["meta"]["missing"] or [f["quote"] for f in fragments] != [inputs[s] for s in slots]:
        raise ValueError("assembly changed or omitted source text: review the input quotes")
    links = [{"fragment_id": f["fragment_id"], "slot": slot, "proposal_anchor": anchor_keys[slot]}
             for slot, f in zip(slots, fragments)]
    docs = {"proposal.json": proposal, "graph.nfg.json": graph, "spec.nfspec.json": spec,
            "plan.nfplan.json": plan, "inputs.json": inputs, "order.json": order,
            "result.meta.json": result["meta"], "provenance.json": provenance,
            "validation.json": validation, "explanation.json": explanation}
    files = {name: canonical_bytes(obj) for name, obj in docs.items()}
    files["result.md"] = markdown.encode()
    receipt = {"schema": "nf-specforge-receipt/1", "state": "executable", "confirmation": approval,
               "plan_digest": plan["digest"], "pending_gates": [g["id"] for g in body["gates"]],
               "source_links": links,
               "files": {name: sha256_hex(data) for name, data in files.items()}}
    return files, receipt


def _check_reviewer(by):
    from ..extension_update import _check_human

    if (not isinstance(by, str) or not re.fullmatch(r"human:[^\W\d_][\w.-]*", by) or not _check_human(by)
            or re.search(r"astra|codex|chatgpt|openai|automation", by, re.I)):
        raise ValueError("by: provide a named human reviewer as human:<name>")


def confirm(root: Path, proposal: dict, *, by: str, confirm_digest: str, out: str) -> dict:
    """Explicit local attestation, not identity authentication. Never overwrite a revision."""
    _check_reviewer(by)
    dest = corpus.local(root, out)
    if dest.exists() or not dest.parent.is_dir():
        raise ValueError("out: choose a new directory under an existing repository folder")
    snapshot = loads_strict(canonical_bytes(proposal))
    graph, spec = _recheck(root, snapshot, confirm_digest)
    approval = {"by": by, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "proposal_digest": confirm_digest}
    files, receipt = _render(graph, spec, snapshot, approval)
    receipt["receipt_digest"] = digest(receipt)
    files["receipt.json"] = canonical_bytes(receipt)
    # Same-volume publication. Only the new private staging area is cleaned up on failure.
    with TemporaryDirectory(dir=dest.parent, prefix=".specforge-") as staging:
        bundle = Path(staging) / "bundle"
        bundle.mkdir()
        for name, data in files.items():
            with (bundle / name).open("xb") as stream:
                stream.write(data)
        for src in snapshot["sources"]:
            raw = corpus.read(root, src["path"], (".txt", ".md"))
            if sha256_hex(raw) != src["sha256"]:
                raise ValueError(f"stale source {src['id']} during render: review the new digest")
        if corpus.local(root, out) != dest or dest.exists():
            raise ValueError("out changed during render: choose a new repository directory")
        bundle.rename(dest)
    return receipt


def verify(root: Path, out: str, receipt_digest: str) -> dict:
    """Compare against the independently retained confirmation digest and live sources, read-only."""
    return _verified_bundle(root, out, receipt_digest)[0]


def _verified_bundle(root, out, receipt_digest):
    receipt = loads_strict(corpus.read(root, f"{out}/receipt.json"))
    if (not isinstance(receipt, dict) or receipt.get("receipt_digest") != receipt_digest
            or digest({k: v for k, v in receipt.items() if k != "receipt_digest"}) != receipt_digest):
        raise ValueError("receipt changed: check the digest returned by confirmation")
    approval = receipt.get("confirmation")
    if (receipt.get("schema") != "nf-specforge-receipt/1" or receipt.get("state") != "executable"
            or not isinstance(receipt.get("files"), dict) or set(receipt["files"]) != _ARTIFACTS
            or not isinstance(approval, dict) or set(approval) != {"by", "at", "proposal_digest"}):
        raise ValueError("incomplete receipt: require the full confirmed bundle and its original digest")
    _check_reviewer(approval["by"])
    try:
        stamp = datetime.fromisoformat(approval["at"])
        if stamp.tzinfo != timezone.utc:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("receipt confirmation: require the original UTC timestamp") from None
    files = {}
    for name, expected in receipt["files"].items():
        raw = corpus.read(root, f"{out}/{name}", (".json", ".md"))
        if sha256_hex(raw) != expected:
            raise ValueError(f"{name} changed: inspect the confirmed revision")
        files[name] = raw
    proposal = loads_strict(files["proposal.json"])
    graph, spec = _recheck(root, proposal, approval["proposal_digest"])
    # Replay only from the revalidated decisions. Never execute or pass through a submitted plan.
    # The original reviewer and UTC time keep the draft order and provenance deterministic.
    replay, expected = _render(graph, spec, proposal, approval)
    for name, raw in replay.items():
        if raw != files[name]:
            raise ValueError(f"receipt replay mismatch in {name}: inspect the original confirmed revision")
    expected["receipt_digest"] = digest(expected)
    if expected["receipt_digest"] != receipt_digest:
        raise ValueError("receipt differs from replay: inspect confirmation, gates and source links")
    return receipt, replay
