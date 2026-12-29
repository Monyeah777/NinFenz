#!/usr/bin/env python
"""Generate the port-provider coverage view from the canonical capability registry.

Source of truth stays app/capability-registry.json. For every op this emits:
  * an input and output opaque nf-port-contract/1 (exact wire shape; no inferred
    cross-op compatibility);
  * one nf-port-provider/1 core_op descriptor that references those two contracts.

No op is dropped, including deprecated operations: they stay visible and are
marked unavailable until explicitly superseded. Semantic port bindings will be
overlaid from an explicit mapping, never guessed from schema similarity.

Usage: python scripts/nf_port_catalog.py --write|--check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "app" / "cli",):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from nf_app.canonical import canonical_bytes  # noqa: E402

REGISTRY = ROOT / "app" / "capability-registry.json"
OUT = ROOT / "app" / "port-capability-catalog.json"
SCHEMA = "nf-port-capability-catalog/1"


def sha(value: object) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def contract(name: str, direction: str, value_schema: dict) -> dict:
    return {
        "schema": "nf-port-contract/1",
        "id": f"nf.op.{name}.{direction}@1",
        "title": f"{name} {direction}",
        "description": (
            f"Opaque wire contract for core op {name}; generated from "
            "app/capability-registry.json. It is compatible only with itself "
            "until an explicit semantic binding is declared."
        ),
        "value_schema": value_schema,
        "implements": [],
    }


#: Base domain contracts grounded in existing NF enum labels (asset kinds and
#: block kinds). They are deliberately few and exact; unrelated kinds never
#: become compatible. Legacy asset contracts explicitly implement one base.
SEMANTIC_ASSET_KINDS = ("text", "file", "image", "fragment", "quote", "report", "pack", "pipeline", "template", "evidence-set")
SEMANTIC_BLOCK_KINDS = ("section", "slot", "paragraph", "list", "table", "code", "quote")
SEMANTIC_BASE_CONTRACTS = [(f"nf.asset.{k}@1", f"NF asset {k}") for k in SEMANTIC_ASSET_KINDS] + [(f"nf.block.{k}@1", f"NF block {k}") for k in SEMANTIC_BLOCK_KINDS]

#: Legacy wire contracts remain opaque about their own shape but explicitly
#: implement the one base domain contract they were classified as.
LEGACY_ASSET_CONTRACTS = [
    *[(f"nf.asset.legacy.{k}@1", f"legacy asset {k}", f"nf.asset.{k}@1") for k in ("text", "file", "image", "fragment", "quote")],
    *[(f"nf.asset.legacy.iade-{k}@1", f"legacy IADE asset {k}", f"nf.asset.{k}@1") for k in ("report", "pack", "pipeline", "template", "evidence-set")],
]

def build() -> dict:
    reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
    entries = reg["entries"]
    contracts: list[dict] = []
    providers: list[dict] = []
    for e in sorted(entries, key=lambda x: x["name"]):
        name = e["name"]
        cin = contract(name, "in", e["input_schema"])
        cout = contract(name, "out", e["output_schema"])
        contracts.extend([cin, cout])
        deprecated = e.get("status") == "deprecated" or e.get("deprecated") is True
        provider = {
            "schema": "nf-port-provider/1",
            "id": f"core_op:{name}",
            "kind": "core_op",
            "version": "1",
            "digest": sha(e),
            "description": e.get("summary") or e.get("title") or name,
            "provides": [{"port": "out", "contract": cout["id"], "required": True, "cardinality": "one"}],
            "requires": [{"port": "in", "contract": cin["id"], "required": True, "cardinality": "one"}],
            "availability": "unavailable" if deprecated else "available",
            "side_effect": "read" if e.get("side_effect") == "none" else "local_write",
            "consent_required": bool(e.get("consent_required")),
            "adapter": {"registry_name": name, "capability": e.get("capability"), "status": e.get("status")},
        }
        providers.append(provider)
    for cid, title in SEMANTIC_BASE_CONTRACTS:
        contracts.append({"schema": "nf-port-contract/1", "id": cid, "title": title, "description": "Explicit semantic base contract grounded in an existing NF enum label; only contracts that explicitly implement it are compatible.", "value_schema": {"type": "object"}, "implements": []})
    for cid, title, base in LEGACY_ASSET_CONTRACTS:
        contracts.append({"schema": "nf-port-contract/1", "id": cid, "title": title, "description": "Legacy adapter wire contract; explicitly implements only its matching base asset contract.", "value_schema": {"type": "object"}, "implements": [base]})
    contracts.sort(key=lambda c: c["id"])
    doc = {
        "schema": SCHEMA,
        "source": "app/capability-registry.json",
        "registry_digest": reg["registry_digest"],
        "registry_version": reg["version"],
        "counts": {
            "entries": len(entries),
            "providers": len(providers),
            "contracts": len(contracts),
            "opaque": len(contracts) - len(SEMANTIC_BASE_CONTRACTS),
            "semantic": len(SEMANTIC_BASE_CONTRACTS),
            "missing": len({e["name"] for e in entries} - {p["adapter"]["registry_name"] for p in providers}),
        },
        "contracts": contracts,
        "providers": providers,
    }
    doc["catalog_digest"] = sha(doc)
    return doc


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    args = ap.parse_args()
    doc = build()
    if args.check:
        if not OUT.is_file():
            print("port capability catalog missing; run --write", file=sys.stderr)
            return 1
        actual = OUT.read_bytes()
        expected = (json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
        if actual != expected:
            print("port capability catalog is stale or modified; run --write", file=sys.stderr)
            return 1
    else:
        OUT.write_bytes((json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8"))
    c = doc["counts"]
    print(f"port capability catalog: entries={c['entries']} providers={c['providers']} contracts={c['contracts']} missing={c['missing']} catalog_digest={doc['catalog_digest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
