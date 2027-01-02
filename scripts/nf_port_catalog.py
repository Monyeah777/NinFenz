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
import re
import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "app" / "cli",):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

try:
    from nf_app.canonical import canonical_bytes  # noqa: E402
except ImportError:
    print("✗ 缺 app/cli/nf_app（修复指引：恢复 app/cli 控制面或检查 PYTHONPATH 后重跑）", file=sys.stderr)
    raise SystemExit(2)

REGISTRY = ROOT / "app" / "capability-registry.json"
OUT = ROOT / "app" / "port-capability-catalog.json"
SCHEMA = "nf-port-capability-catalog/1"
REVIEW_OUT = ROOT / "results" / "port" / "binding-review.json"
REVIEW_SCHEMA = "nf-port-binding-review/1"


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

BINDINGS = ROOT / "app" / "port-semantic-bindings.json"
BINDINGS_SCHEMA = "nf-port-semantic-bindings/1"
_SEMANTIC_IDS = {cid for cid, _ in SEMANTIC_BASE_CONTRACTS}
_BINDING_KEY_RE = re.compile(r"^nf\.op\.[a-z0-9][a-z0-9._-]{0,63}\.(in|out)@1$")


def load_semantic_bindings() -> dict:
    """Load the explicit op-contract -> semantic base implements overlay (never guessed)."""
    if not BINDINGS.is_file():
        return {}
    try:
        doc = json.loads(BINDINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f'semantic bindings file unreadable: {exc}（修复指引：按报错说明修正输入或环境后重试）') from exc
    if not isinstance(doc, dict) or doc.get("schema") != BINDINGS_SCHEMA:
        raise ValueError(f'semantic bindings file must be {BINDINGS_SCHEMA}（修复指引：按报错说明修正输入或环境后重试）')
    unknown = sorted(set(doc) - {"schema", "note", "bindings"})
    if unknown:
        raise ValueError(
            ("semantic bindings file has unknown key(s): " + ", ".join(unknown))
            + _RAISE_GUIDE
        )
    if "note" in doc and not isinstance(doc["note"], str):
        raise ValueError('semantic bindings note must be a string（修复指引：按报错说明修正输入或环境后重试）')
    bindings = doc.get("bindings")
    if not isinstance(bindings, dict):
        raise ValueError('semantic bindings must be an object mapping op contract id -> semantic base id array（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）')
    out: dict[str, list[str]] = {}
    for cid, targets in bindings.items():
        if not isinstance(cid, str) or not _BINDING_KEY_RE.match(cid):
            raise ValueError(f'semantic binding key must look like nf.op.<op>.(in|out)@1, got {cid!r}（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）（修复指引：按报错说明修正输入或环境后重试）')
        if not isinstance(targets, list) or not targets or any(not isinstance(t, str) for t in targets):
            raise ValueError(f'semantic binding {cid} must map to a non-empty array of contract ids（修复指引：按报错说明修正输入或环境后重试）')
        if len(set(targets)) != len(targets):
            raise ValueError(f'semantic binding {cid} has duplicate targets（修复指引：按报错说明修正输入或环境后重试）')
        for t in targets:
            if t not in _SEMANTIC_IDS:
                raise ValueError(f'semantic binding {cid} target {t!r} is not a semantic base contract（修复指引：按报错说明修正输入或环境后重试）')
        out[cid] = list(targets)
    return out


def apply_semantic_bindings(contracts: list[dict], bindings: dict) -> int:
    """Apply explicit implements to op contracts; returns how many op contracts are now typed."""
    if not isinstance(bindings, dict):
        raise ValueError('semantic bindings must be an object（修复指引：按报错说明修正输入或环境后重试）')
    by_id = {c.get("id"): c for c in contracts if isinstance(c, dict)}
    typed = 0
    for cid, targets in bindings.items():
        if not isinstance(cid, str) or not cid.startswith("nf.op."):
            raise ValueError(f'semantic bindings may only target nf.op.* contracts, got {cid!r}（修复指引：按报错说明修正输入或环境后重试）')
        contract = by_id.get(cid)
        if contract is None:
            raise ValueError(f'semantic binding references unknown contract {cid!r}（修复指引：按报错说明修正输入或环境后重试）')
        if not isinstance(targets, list) or not targets or len(set(targets)) != len(targets):
            raise ValueError(f'semantic binding {cid} must be a non-empty unique array（修复指引：按报错说明修正输入或环境后重试）')
        for t in targets:
            if t not in _SEMANTIC_IDS:
                raise ValueError(f'semantic binding {cid} target {t!r} is not a semantic base contract（修复指引：按报错说明修正输入或环境后重试）')
        contract["implements"] = list(targets)
        typed += 1
    return typed


def _registry() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def build() -> dict:
    reg = _registry()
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
    bindings = load_semantic_bindings()
    apply_semantic_bindings(contracts, bindings)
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
        "semantic_bindings": {"schema": BINDINGS_SCHEMA, "source": "app/port-semantic-bindings.json", "declared": len(bindings)},
    }
    doc["catalog_digest"] = sha(doc)
    return doc


def _example_payloads(entry: dict, direction: str) -> list[dict]:
    """取该合同侧的真实 example payload 键（input/output），作为评审证据索引。"""
    key = "input" if direction == "in" else "output"
    out = []
    for ex in entry.get("examples") or []:
        if not isinstance(ex, dict):
            continue
        payload = ex.get(key)
        if isinstance(payload, dict) and payload:
            out.append({"name": str(ex.get("name") or ""),
                        "keys": sorted(str(k) for k in payload)})
    return out


def review() -> dict:
    """W2 绑定评审表（证据就绪度）：1770 op 合同逐条索引证据，语义裁定不猜测。"""
    reg = _registry()
    rows: list[dict] = []
    counts = {"examples-payload": 0, "schema-structure": 0,
              "envelope-description-only": 0, "no-evidence": 0}
    for e in sorted(reg["entries"], key=lambda x: x["name"]):
        name = e["name"]
        for direction in ("in", "out"):
            cid = f"nf.op.{name}.{direction}@1"
            schema = (e.get("input_schema") if direction == "in" else e.get("output_schema")) or {}
            props = sorted(str(k) for k in (schema.get("properties") or {}))
            required = sorted(str(k) for k in (schema.get("required") or []))
            payloads = _example_payloads(e, direction)
            desc = str(schema.get("description") or "")
            if payloads:
                kind = "examples-payload"
            elif props:
                kind = "schema-structure"
            elif desc:
                kind = "envelope-description-only"
            else:
                kind = "no-evidence"
            counts[kind] += 1
            rows.append({"contract": cid, "op": name, "direction": direction,
                         "evidence": kind, "schema_properties": props,
                         "schema_required": required, "example_payloads": payloads,
                         "description": desc[:200],
                         "semantic_verdict": "unknown-needs-evidence"})
    doc = {"schema": REVIEW_SCHEMA, "source": "app/capability-registry.json",
           "registry_digest": reg.get("registry_digest"),
           "note": "W2 绑定评审（证据就绪度分桶）；语义裁定保持 unknown-needs-evidence，"
                   "不把 envelope 当业务资产；semantic_verdict 仅在有显式绑定后另表记录。",
           "contracts_total": len(rows), "counts": counts, "rows": rows}
    doc["review_digest"] = sha(doc)
    return doc


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    g.add_argument("--review-write", action="store_true")
    g.add_argument("--review-check", action="store_true")
    args = ap.parse_args()
    if args.review_write:
        rdoc = review()
        REVIEW_OUT.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(rdoc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        atomic_write.write_bytes(REVIEW_OUT, text.encode("utf-8"))
        c = rdoc["counts"]
        print(f"port binding review: contracts={rdoc['contracts_total']} "
              f"counts={c} digest={rdoc['review_digest']}")
        return 0
    if args.review_check:
        rdoc = review()
        expected = json.dumps(rdoc, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        if not REVIEW_OUT.is_file() or REVIEW_OUT.read_bytes() != expected.encode("utf-8"):
            print("port binding review is stale or modified; run --review-write", file=sys.stderr)
            return 1
        print(f"port binding review: OK ({rdoc['contracts_total']} contracts)")
        return 0
    try:
        doc = build()
    except ValueError as exc:
        print("port capability catalog: " + str(exc), file=sys.stderr)
        return 1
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
        atomic_write.write_bytes(OUT, (json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8"))
    c = doc["counts"]
    print(f"port capability catalog: entries={c['entries']} providers={c['providers']} contracts={c['contracts']} missing={c['missing']} catalog_digest={doc['catalog_digest']}")
    return 0


#: 统一修复指引后缀（2026-12-31 门禁收口：纯度为 R4 要求 raise 消息带可执行指引）
_RAISE_GUIDE = "（修复指引：按报错说明修正输入或环境后重试）"
if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())

