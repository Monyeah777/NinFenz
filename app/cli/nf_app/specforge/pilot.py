"""Reproducible Data Package pilot. Live mode never confirms, publishes, or retries."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from jsonschema import Draft202012Validator

from .. import core
from ..canonical import digest, loads_strict
from ..errors import AppError
from ..paths import repo_root
from . import _assess, _prepare, _verified_bundle, astra, confirm, corpus

BASE = "app/fixtures/specforge_datapackage"
LIMIT = 24_000


def envelope_schema():
    """Local pilot schema for the review envelope, separate from the wire response schema."""
    text = {"type": "string", "minLength": 1}
    integer = {"type": "integer", "minimum": 0}
    sha = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
    obj = astra._obj
    anchor = obj(source_id=text, path=text, sha256=sha, paragraph={"type": "integer", "minimum": 1},
                 quote=text, start=integer, end=integer)
    source = obj(id=text, path=text, sha256=sha, chunks=integer, paragraphs=integer, selected=integer)
    return obj(schema={"const": "nf-plan-proposal/1"},
               state={"enum": ["pending_confirmation", "missing_evidence", "conflict"]},
               origin={"enum": ["offline", astra.MODEL]}, candidate=astra.response_schema(),
               request_digest=sha, proposal_digest=sha, sources={"type": "array", "items": source,
                                                              "minItems": 5, "maxItems": 5},
               anchors={"type": "object", "additionalProperties": {
                   "type": "array", "items": anchor, "minItems": 1, "uniqueItems": True}},
               anchor_unit={"const": "unicode_code_points_0_based_end_exclusive"},
               catalog={"type": "object", "additionalProperties": obj(id=text, version=text, digest=sha)},
               budget=obj(input_limit={"const": LIMIT}, estimated_input_tokens=integer,
                          max_output_tokens={"const": 8192}, usage={"oneOf": [{"type": "null"},
                              obj(input_tokens=integer, cached_tokens=integer, output_tokens=integer)]},
                          long_context={"type": "boolean"}, cost_basis=text, long_rate_estimate_nano_usd=integer))


def _measure(body, chunks, manifest):
    """Count every decision and citation, including ones after the first bad quote."""
    result = {"response_schema_valid": Draft202012Validator(astra.response_schema()).is_valid(body)}
    if not result["response_schema_valid"]:
        return result
    rows = [body["goal"]]
    for key in ("modules", "slots", "inputs", "gates", "acceptance", "conflicts"):
        rows.extend(body[key])
    total = matched = covered = 0
    unique = set()
    for row in rows:
        spans = set()
        for ref in row["evidence"]:
            total += 1
            try:
                a = corpus.locate(ref, chunks, manifest, "citation")
            except ValueError:
                continue
            matched += 1
            spans.add((a["sha256"], a["start"], a["end"]))
        unique.update(spans)
        covered += int(bool(spans) and len(spans) == len(row["evidence"]))
    result.update(decisions=len(rows), fully_anchored=covered, citations=total, exact_quotes=matched,
                  unique_spans=len(unique), cited_sources=len({s[0] for s in unique}),
                  unsupported=len(body["unsupported"]), conflicts=len(body["conflicts"]),
                  open_questions=len(body["open_questions"]))
    return result


def _execution(root, out, receipt_digest):
    receipt, docs = _verified_bundle(root, out, receipt_digest)
    plan = loads_strict(docs["plan.nfplan.json"])
    explanation = loads_strict(docs["explanation.json"])
    validation = loads_strict(docs["validation.json"])
    with TemporaryDirectory(dir=root, prefix=".specforge-run-") as work:
        run = core.call_ok("assemble-run", {"plan": plan, "mode": "all", "run_dir": str(Path(work) / "run")})
    return {"plan": plan["schema"], "plan_digest": receipt["plan_digest"],
            "assembly": "verified", "coverage": explanation["coverage"],
            "L1": validation["verdict"], "run_status": run["status"], "pending_gates": receipt["pending_gates"]}


def evaluate(root: Path, *, live: bool) -> dict:
    sources = loads_strict(corpus.read(root, f"{BASE}/sources.json"))
    upstream = loads_strict(corpus.read(root, f"{BASE}/upstream.json"))
    prepared = _prepare(root, sources, LIMIT)
    _, manifest, chunks, request = prepared
    if ({s["id"]: s["sha256"] for s in manifest} !=
            {k: v["sha256"] for k, v in upstream["sources"].items()}):
        raise ValueError("pilot source differs from pinned upstream hashes: inspect the corpus")
    if request["max_output_tokens"] != 8192 or LIMIT > 64000:
        raise ValueError("pilot budget changed: require at most 64000 input and 8192 output")
    report = {"mode": "astra" if live else "offline_control", "revision": upstream["revision"],
              "model": astra.MODEL if live else None, "request_digest": digest(request),
              "sources": manifest, "input_limit": LIMIT, "estimated_input_tokens": astra.estimate(request),
              "max_output_tokens": request["max_output_tokens"], "calls": 0, "latency_ms": None,
              "usage": None, "long_rate_estimate_nano_usd": None, "metrics": None, "execution": None}
    usage = None
    if live:
        if not os.environ.get("OPENAI_API_KEY", "").strip():
            return dict(report, status="BLOCKED", reason="OPENAI_API_KEY absent")
        report["calls"] = 1
        start = perf_counter()
        try:
            body, usage = astra.astra(request)
        except ValueError as exc:
            report.update(status="FAILED", reason=str(exc))
            return report
        finally:
            report["latency_ms"] = round((perf_counter() - start) * 1000)
        cost = astra.budget(request, LIMIT, usage)
        report.update(usage=usage, long_context=cost["long_context"],
                      long_rate_estimate_nano_usd=cost["long_rate_estimate_nano_usd"])
    else:
        body = loads_strict(corpus.read(root, f"{BASE}/offline-control.json"))
    metrics = report["metrics"] = _measure(body, chunks, manifest)
    try:
        proposal, _ = _assess(prepared, LIMIT, body, usage, astra.MODEL if live else "offline")
    except (ValueError, AppError) as exc:
        return dict(report, status="REJECTED", reason=str(exc))
    metrics["proposal_schema_valid"] = Draft202012Validator(envelope_schema()).is_valid(proposal)
    if not metrics["proposal_schema_valid"]:
        return dict(report, status="REJECTED", reason="pilot envelope schema mismatch")
    report.update(status=proposal["state"], proposal_digest=proposal["proposal_digest"])
    if live:
        # Return the review to stdout for explicit human review. Do not simulate a reviewer here.
        report["proposal"] = proposal
    elif proposal["state"] == "pending_confirmation":
        with TemporaryDirectory(dir=root, prefix=".specforge-control-") as work:
            sandbox = Path(work)
            for rel in sources.values():
                dest = sandbox / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(corpus.read(root, rel, (".md",)))
            receipt = confirm(sandbox, proposal, by="human:FixtureReviewer",
                              confirm_digest=proposal["proposal_digest"], out="control")
            report["execution"] = _execution(sandbox, "control", receipt["receipt_digest"])
            report["execution"]["confirmation"] = "offline test simulation only"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true", help="exercise the reference decisions locally")
    mode.add_argument("--astra", action="store_true", help="one billable request, no automatic retries")
    mode.add_argument("--confirmed-out", help="check a separately confirmed bundle and run up to its gate")
    parser.add_argument("--receipt-digest")
    args = parser.parse_args()
    if bool(args.confirmed_out) != bool(args.receipt_digest):
        parser.error("supply --confirmed-out and --receipt-digest together")
    if args.confirmed_out:
        report = _execution(repo_root(), args.confirmed_out, args.receipt_digest)
    else:
        report = evaluate(repo_root(), live=args.astra)
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return int(report.get("status") in ("BLOCKED", "REJECTED", "FAILED"))


if __name__ == "__main__":
    raise SystemExit(main())
