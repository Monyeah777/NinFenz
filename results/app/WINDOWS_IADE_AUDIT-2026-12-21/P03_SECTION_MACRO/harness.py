#!/usr/bin/env python3
"""P-03 scratch-only section-macro harness (Python stdlib only).

Not a production schema, gate, baseline, or test-list change. The harness reads the
two community module docs in place, builds a scratch section graph, evaluates the
three admissions, rewrites by macro, expands and checks sha256, and runs negatives.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


def _find_root(start: Path) -> Path:
    for p in [start, *start.parents]:
        if (p / "verify.sh").is_file() and (p / "04_模块库").is_dir():
            return p
    raise SystemExit("cannot locate NinFenz root from " + str(start))


HERE = Path(__file__).resolve().parent
ROOT = _find_root(HERE)
CANDIDATE_PATH = HERE / "candidate.json"
GRAPH_PATH = HERE / "section-graph.json"


def canonical_bytes(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_pretty(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    path.write_bytes(data)


def write_canonical(path: Path, obj) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = canonical_bytes(obj)
    path.write_bytes(data)
    return data


def doc_lines(root: Path, relpath: str):
    text = (root / relpath).read_bytes().decode("utf-8")
    return text.splitlines(keepends=True)


def find_heading(lines, heading: str) -> int:
    matches = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == heading]
    if len(matches) != 1:
        raise ValueError("heading not found exactly once: %r (%d matches)" % (heading, len(matches)))
    return matches[0]


def section_end(lines, start_idx: int, heading: str) -> int:
    level = len(heading) - len(heading.lstrip("#"))
    for j in range(start_idx + 1, len(lines)):
        m = re.match(r"^(#{1,6})\s", lines[j])
        if m and len(m.group(1)) <= level:
            return j
    return len(lines)


def extract_section(root: Path, relpath: str, heading: str):
    lines = doc_lines(root, relpath)
    i = find_heading(lines, heading)
    j = section_end(lines, i, heading)
    text = "".join(lines[i:j])
    return {
        "text": text,
        "start": i + 1,
        "end": j,
        "sha256": sha256_bytes(text.encode("utf-8")),
    }


def make_internal_edges(occ_id: str, order, node_ids):
    return [
        {
            "id": "%s.weak.%d" % (occ_id, k),
            "from": node_ids[order[k]],
            "to": node_ids[order[k + 1]],
            "kind": "weak_order",
            "ports": [],
        }
        for k in range(len(order) - 1)
    ]


def make_external_edges(occ_id: str, node_ids, interface, port_map):
    edges = []
    for role in sorted(interface.get("in", {})):
        for abstract in sorted(interface["in"][role]):
            concrete = port_map[abstract]
            edges.append({
                "id": "%s.in.%s.%s" % (occ_id, role, abstract),
                "from": "EXTERNAL:asset_bundle",
                "to": node_ids[role],
                "kind": "depends",
                "external": True,
                "direction": "in",
                "ports": [concrete],
            })
    for role in sorted(interface.get("out", {})):
        for abstract in sorted(interface["out"][role]):
            concrete = port_map[abstract]
            edges.append({
                "id": "%s.out.%s.%s" % (occ_id, role, abstract),
                "from": node_ids[role],
                "to": "EXTERNAL:consumer",
                "kind": "produces",
                "external": True,
                "direction": "out",
                "ports": [concrete],
            })
    return edges


def build_graph(root: Path, candidate):
    nodes = []
    edges = []
    documents = {}
    for occ in candidate["occurrences"]:
        raw = (root / occ["path"]).read_bytes()
        documents[occ["id"]] = {"path": occ["path"], "sha256": sha256_bytes(raw)}
        for role in candidate["roles"]:
            heading = candidate["headings"][role]
            sec = extract_section(root, occ["path"], heading)
            in_ports = [
                {"name": occ["port_map"][a], "type": t}
                for a, t in sorted(candidate["interface"].get("in", {}).get(role, {}).items())
            ]
            out_ports = [
                {"name": occ["port_map"][a], "type": t}
                for a, t in sorted(candidate["interface"].get("out", {}).get(role, {}).items())
            ]
            rs = candidate["role_specs"][role]
            source = {
                "path": occ["path"],
                "heading": heading,
                "start": sec["start"],
                "end": sec["end"],
                "sha256": sec["sha256"],
            }
            nodes.append({
                "id": occ["nodes"][role],
                "role": role,
                "in_ports": in_ports,
                "out_ports": out_ports,
                "resource_family": rs["resource_family"],
                "verifier_hooks": list(rs["verifier_hooks"]),
                "source": source,
            })
        node_ids = {role: occ["nodes"][role] for role in candidate["roles"]}
        edges += make_internal_edges(occ["id"], candidate["contract"]["order"], node_ids)
        edges += make_external_edges(occ["id"], node_ids, candidate["interface"], occ["port_map"])
    return {
        "schema": "nf-p03-section-graph/1-scratch",
        "motif_id": candidate["motif_id"],
        "note": "Scratch-only section graph derived from the untouched source docs. Nodes model selected sections as typed operations; source.start/end are 1-based inclusive line numbers and sha256 covers the exact UTF-8 bytes of those lines (line terminators included).",
        "candidate_sha256": sha256_bytes(canonical_bytes(candidate)),
        "documents": documents,
        "nodes": nodes,
        "edges": edges,
        "verifier_hook_evidence": candidate["verifier_hook_evidence"],
    }


def derive_template(text: str, bindings) -> str:
    t = text
    for k, v in sorted(bindings.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if not v:
            raise ValueError("empty binding for " + k)
        t = t.replace(v, "{{" + k + "}}")
    return t


def render_template(template: str, bindings) -> str:
    s = template
    for k, v in sorted(bindings.items(), key=lambda kv: (-len(kv[0]), kv[0])):
        s = s.replace("{{" + k + "}}", v)
    return s


def build_macro(root: Path, candidate):
    roles = list(candidate["roles"])
    texts = {}
    for occ in candidate["occurrences"]:
        texts[occ["id"]] = {}
        for role in roles:
            texts[occ["id"]][role] = extract_section(root, occ["path"], candidate["headings"][role])["text"]
    first = candidate["occurrences"][0]
    templates = {}
    for role in roles:
        templates[role] = derive_template(texts[first["id"]][role], first["bindings"])
    render_ok = {}
    for occ in candidate["occurrences"]:
        render_ok[occ["id"]] = {}
        for role in roles:
            rendered = render_template(templates[role], occ["bindings"])
            render_ok[occ["id"]][role] = rendered == texts[occ["id"]][role]
            if not render_ok[occ["id"]][role]:
                raise ValueError("template does not round-trip for %s/%s" % (occ["id"], role))
    macro = {
        "id": candidate["motif_id"],
        "roles": roles,
        "role_specs": copy.deepcopy(candidate["role_specs"]),
        "interface": copy.deepcopy(candidate["interface"]),
        "contract": copy.deepcopy(candidate["contract"]),
        "templates": templates,
    }
    return macro, texts, render_ok


def verify_source_slices(root: Path, graph):
    failures = []
    checked = 0
    for node in graph["nodes"]:
        src = node["source"]
        lines = doc_lines(root, src["path"])
        start, end = src["start"], src["end"]
        text = "".join(lines[start - 1:end])
        ok = True
        if not text.splitlines(keepends=True):
            ok = False
        elif text.splitlines(keepends=True)[0].rstrip("\r\n") != src["heading"]:
            ok = False
        if sha256_bytes(text.encode("utf-8")) != src["sha256"]:
            ok = False
        checked += 1
        if not ok:
            failures.append(node["id"])
    return {"checked": checked, "passed": checked - len(failures), "failed": failures, "all_pass": not failures}


def _add_conflict(conflicts, seen, invalid, conflict, involved=()):
    key = canonical_bytes(conflict)
    if key not in seen:
        seen.add(key)
        conflicts.append(conflict)
    invalid.update(involved)


def find_conflicts(graph, candidate):
    conflicts = []
    seen = set()
    invalid = set()
    lookup = defaultdict(list)
    for n in graph["nodes"]:
        lookup[n["id"]].append(n)
    id_occ = defaultdict(set)
    for occ in candidate["occurrences"]:
        for role, nid in occ["nodes"].items():
            id_occ[nid].add(occ["id"])
    counts = Counter(n["id"] for n in graph["nodes"])
    for nid, count in sorted(counts.items()):
        if count > 1:
            involved = sorted(id_occ.get(nid, set()))
            _add_conflict(conflicts, seen, invalid, {
                "type": "duplicate_node_id", "node_id": nid, "count": count, "occurrences": involved
            }, involved)
    for nid, occs in sorted(id_occ.items()):
        if len(occs) > 1:
            involved = sorted(occs)
            _add_conflict(conflicts, seen, invalid, {
                "type": "cross_occurrence_shared_node", "node_id": nid, "occurrences": involved
            }, involved)
    for node in graph["nodes"]:
        nid = node["id"]
        involved = sorted(id_occ.get(nid, set()))
        nin = [p["name"] for p in node.get("in_ports", [])]
        nout = [p["name"] for p in node.get("out_ports", [])]
        for direction, names in (("in", nin), ("out", nout)):
            for name, count in sorted(Counter(names).items()):
                if count > 1:
                    _add_conflict(conflicts, seen, invalid, {
                        "type": "duplicate_port_name", "node_id": nid, "direction": direction,
                        "port": name, "count": count, "occurrences": involved
                    }, involved)
        for name in sorted(set(nin) & set(nout)):
            _add_conflict(conflicts, seen, invalid, {
                "type": "port_direction_conflict", "node_id": nid, "port": name, "occurrences": involved
            }, involved)
    for occ in candidate["occurrences"]:
        oid = occ["id"]
        pm = occ.get("port_map", {})
        for role in candidate["roles"]:
            nid = occ["nodes"].get(role)
            found_nodes = lookup.get(nid, [])
            if not found_nodes:
                _add_conflict(conflicts, seen, invalid, {
                    "type": "occurrence_node_missing", "occurrence": oid, "role": role, "node_id": nid
                }, [oid])
                continue
            for direction, iface_key, port_key in (("in", "in", "in_ports"), ("out", "out", "out_ports")):
                for abstract, typ in sorted(candidate["interface"].get(iface_key, {}).get(role, {}).items()):
                    if abstract not in pm:
                        _add_conflict(conflicts, seen, invalid, {
                            "type": "port_map_missing", "occurrence": oid, "role": role,
                            "abstract_port": abstract, "direction": direction
                        }, [oid])
                        continue
                    concrete = pm[abstract]
                    if len(found_nodes) == 1:
                        bound = [p for p in found_nodes[0].get(port_key, []) if p["name"] == concrete]
                        if not bound:
                            _add_conflict(conflicts, seen, invalid, {
                                "type": "port_binding_missing", "occurrence": oid, "role": role,
                                "abstract_port": abstract, "concrete_port": concrete, "direction": direction
                            }, [oid])
        for direction, iface_key in (("in", "in"), ("out", "out")):
            concrete_to_abstract = defaultdict(list)
            for role in candidate["roles"]:
                for abstract in candidate["interface"].get(iface_key, {}).get(role, {}):
                    if abstract in pm:
                        concrete_to_abstract[pm[abstract]].append(abstract)
            for concrete, abstracts in sorted(concrete_to_abstract.items()):
                if len(abstracts) > 1:
                    _add_conflict(conflicts, seen, invalid, {
                        "type": "port_map_collision", "occurrence": oid, "direction": direction,
                        "concrete_port": concrete, "abstract_ports": sorted(abstracts)
                    }, [oid])
    declared_ids = [occ["id"] for occ in candidate["occurrences"]]
    invalid = {i for i in invalid if i in declared_ids}
    counted = [i for i in declared_ids if i not in invalid]
    return {
        "declared_occurrences": declared_ids,
        "counted_occurrences": counted,
        "invalid_occurrences": sorted(invalid),
        "frequency": len(counted),
        "distinct_documents": len({occ["path"] for occ in candidate["occurrences"] if occ["id"] in counted}),
        "conflicts": conflicts,
    }


def _occ_by_id(candidate, oid):
    return next(occ for occ in candidate["occurrences"] if occ["id"] == oid)


def _lookup(graph):
    d = defaultdict(list)
    for n in graph["nodes"]:
        d[n["id"]].append(n)
    return d


def evaluate_interface(graph, candidate, macro, counted_ids):
    lookup = _lookup(graph)
    result_occs = []
    ok_all = bool(counted_ids)
    for oid in counted_ids:
        occ = _occ_by_id(candidate, oid)
        mismatches = []
        for role in macro["roles"]:
            nid = occ["nodes"].get(role)
            found = lookup.get(nid, [])
            if len(found) != 1:
                mismatches.append({"role": role, "field": "node", "message": "missing or ambiguous node", "node_id": nid})
                continue
            node = found[0]
            if node.get("role") != role:
                mismatches.append({"role": role, "field": "role", "expected": role, "actual": node.get("role")})
            rs = macro["role_specs"][role]
            if node.get("resource_family") != rs["resource_family"]:
                mismatches.append({"role": role, "field": "resource_family", "expected": rs["resource_family"], "actual": node.get("resource_family")})
            if sorted(node.get("verifier_hooks", [])) != sorted(rs["verifier_hooks"]):
                mismatches.append({"role": role, "field": "verifier_hooks", "expected": sorted(rs["verifier_hooks"]), "actual": sorted(node.get("verifier_hooks", []))})
            for direction, iface_key, port_key in (("in", "in", "in_ports"), ("out", "out", "out_ports")):
                expected = macro["interface"].get(iface_key, {}).get(role, {})
                actual_ports = node.get(port_key, [])
                expected_names = set()
                for abstract, etype in sorted(expected.items()):
                    concrete = occ["port_map"][abstract]
                    expected_names.add(concrete)
                    foundp = [p for p in actual_ports if p["name"] == concrete]
                    if len(foundp) == 0:
                        mismatches.append({"role": role, "field": direction + "_port", "port": abstract, "concrete_port": concrete, "message": "missing port"})
                    elif len(foundp) > 1:
                        mismatches.append({"role": role, "field": direction + "_port", "port": abstract, "concrete_port": concrete, "message": "duplicate port name"})
                    elif foundp[0].get("type") != etype:
                        mismatches.append({"role": role, "field": direction + "_port", "port": abstract, "concrete_port": concrete, "message": "type mismatch", "expected_type": etype, "actual_type": foundp[0].get("type")})
                for p in actual_ports:
                    if p["name"] not in expected_names:
                        mismatches.append({"role": role, "field": direction + "_port_extra", "concrete_port": p["name"], "message": "port not in macro interface"})
        passed = not mismatches
        ok_all = ok_all and passed
        result_occs.append({"occurrence": oid, "pass": passed, "mismatches": mismatches})
    return {
        "pass": ok_all,
        "checked_occurrences": list(counted_ids),
        "occurrences": result_occs,
        "reason": None if ok_all else "signature/resource/verifier mismatch or no counted occurrence",
    }


def evaluate_execution(graph, candidate, macro, counted_ids):
    if not counted_ids:
        return {"pass": False, "checked_occurrences": [], "reason": "no non-conflicting occurrences"}
    per_occ = []
    ok_all = True
    order = macro["contract"]["order"]
    for oid in counted_ids:
        occ = _occ_by_id(candidate, oid)
        node_ids = {occ["nodes"][r] for r in macro["roles"]}
        unresolved = []
        unexposed = []
        for role in macro["roles"]:
            nid = occ["nodes"][role]
            for abstract in sorted(macro["interface"].get("in", {}).get(role, {})):
                concrete = occ["port_map"][abstract]
                arriving = [e for e in graph["edges"] if e.get("to") == nid and concrete in e.get("ports", []) and e.get("kind") in ("depends", "weak_order")]
                if not arriving:
                    unresolved.append({"role": role, "port": concrete})
            for abstract in sorted(macro["interface"].get("out", {}).get(role, {})):
                concrete = occ["port_map"][abstract]
                leaving = [e for e in graph["edges"] if e.get("from") == nid and concrete in e.get("ports", []) and e.get("kind") in ("depends", "produces")]
                if not leaving:
                    unexposed.append({"role": role, "port": concrete})
        expected_pairs = [(occ["nodes"][order[i]], occ["nodes"][order[i + 1]]) for i in range(len(order) - 1)]
        actual_pairs = [
            (e["from"], e["to"])
            for e in graph["edges"]
            if not e.get("external") and e.get("kind") == "weak_order" and e["from"] in node_ids and e["to"] in node_ids
        ]
        order_ok = actual_pairs == expected_pairs
        passed = not unresolved and not unexposed and order_ok
        ok_all = ok_all and passed
        per_occ.append({
            "occurrence": oid,
            "pass": passed,
            "unresolved_inputs": unresolved,
            "unexposed_outputs": unexposed,
            "weak_order_edges": ["%s->%s" % pair for pair in actual_pairs],
            "order_matches_contract": order_ok,
        })
    return {
        "pass": ok_all,
        "checked_occurrences": list(counted_ids),
        "occurrences": per_occ,
        "rule": "every in-port is supplied by an internal dependency or exposed as a macro input; every out-port is consumed internally or exposed as a macro output; internal weak order matches the contract",
        "reason": None if ok_all else "unresolved dependency, unexposed output, or order mismatch",
    }


def evaluate_verification(graph, candidate, macro, counted_ids):
    if not counted_ids:
        return {"pass": False, "checked_occurrences": [], "reason": "no non-conflicting occurrences"}
    lookup = _lookup(graph)
    effectful = list(macro["contract"].get("effectful_roles", []))
    requirements = macro["contract"].get("verifier_requirements", {})
    known = set(candidate.get("verifier_hook_evidence", {}).keys())
    checks = []
    ok_all = True
    for oid in counted_ids:
        occ = _occ_by_id(candidate, oid)
        for role in effectful:
            node = lookup[occ["nodes"][role]][0]
            node_hooks = sorted(node.get("verifier_hooks", []))
            contract_hooks = sorted(requirements.get(role, []))
            reachable = sorted(set(node_hooks) & set(contract_hooks) & known)
            unknown = sorted((set(node_hooks) | set(contract_hooks)) - known)
            reasons = []
            if not requirements.get(role):
                reasons.append("contract has no verifier requirement for effectful role")
            if not node_hooks:
                reasons.append("effectful node has no verifier hook (not fabricated)")
            if not reachable:
                reasons.append("no reachable verifier hook in contract")
            if unknown:
                reasons.append("unknown verifier hook id(s): " + ",".join(unknown))
            passed = bool(reachable) and not unknown and bool(requirements.get(role))
            ok_all = ok_all and passed
            checks.append({
                "occurrence": oid,
                "role": role,
                "node_hooks": node_hooks,
                "contract_hooks": contract_hooks,
                "reachable_hooks": reachable,
                "unknown_hooks": unknown,
                "pass": passed,
                "reasons": reasons,
            })
    return {
        "pass": ok_all,
        "effectful_roles": effectful,
        "known_hook_ids": sorted(known),
        "checks": checks,
        "rule": "for every effectful role of every counted occurrence, node.verifier_hooks and contract.verifier_requirements must share at least one known existing verifier hook",
        "reason": None if ok_all else "at least one effectful role has no reachable verifier hook",
    }


def evaluate(root: Path, candidate, graph, macro_override=None):
    base_macro, texts, render_ok = build_macro(root, candidate)
    macro = macro_override if macro_override is not None else base_macro
    src = verify_source_slices(root, graph)
    occ_info = find_conflicts(graph, candidate)
    counted = occ_info["counted_occurrences"]
    interface = evaluate_interface(graph, candidate, macro, counted)
    execution = evaluate_execution(graph, candidate, macro, counted)
    verification = evaluate_verification(graph, candidate, macro, counted)
    freq_ok = occ_info["frequency"] >= 2 and occ_info["distinct_documents"] >= 2
    eligible = bool(src["all_pass"] and freq_ok and interface["pass"] and execution["pass"] and verification["pass"])
    return {
        "source_integrity": src,
        "occurrences": occ_info,
        "frequency_ok": freq_ok,
        "template_roundtrip": render_ok,
        "admissions": {
            "interface_stable": interface,
            "execution_closed": execution,
            "verification_reachable": verification,
        },
        "dictionary_eligible": eligible,
        "_macro": macro,
        "_texts": texts,
    }


def compress_graph(graph, candidate, macro):
    lookup = _lookup(graph)
    roles = macro["roles"]
    rules = []
    for occ in candidate["occurrences"]:
        rules.append({
            "occurrence": occ["id"],
            "macro": macro["id"],
            "bindings": dict(occ["bindings"]),
            "port_map": dict(occ["port_map"]),
            "source_expansion": [occ["nodes"][role] for role in roles],
        })
    provenance = {}
    for node in graph["nodes"]:
        if node["id"] in provenance:
            raise ValueError("duplicate provenance node id: " + node["id"])
        provenance[node["id"]] = copy.deepcopy(node["source"])
    rewritten_nodes = [
        {"id": occ["id"] + ".M_g", "macro": macro["id"], "occurrence": occ["id"]}
        for occ in candidate["occurrences"]
    ]
    rewritten_edges = []
    for occ in candidate["occurrences"]:
        mid = occ["id"] + ".M_g"
        for role in sorted(macro["interface"].get("in", {})):
            for abstract in sorted(macro["interface"]["in"][role]):
                rewritten_edges.append({
                    "id": "%s.in.%s.%s" % (occ["id"], role, abstract),
                    "from": "EXTERNAL:asset_bundle",
                    "to": mid,
                    "kind": "depends",
                    "external": True,
                    "direction": "in",
                    "ports": [abstract],
                })
        for role in sorted(macro["interface"].get("out", {})):
            for abstract in sorted(macro["interface"]["out"][role]):
                rewritten_edges.append({
                    "id": "%s.out.%s.%s" % (occ["id"], role, abstract),
                    "from": mid,
                    "to": "EXTERNAL:consumer",
                    "kind": "produces",
                    "external": True,
                    "direction": "out",
                    "ports": [abstract],
                })
    return {
        "schema": "nf-p03-compressed-section-graph/1-scratch",
        "dictionary": {"macro": macro, "rules": rules, "provenance": provenance},
        "nodes": rewritten_nodes,
        "external_edges": rewritten_edges,
    }


def expand_compressed(compressed):
    macro = compressed["dictionary"]["macro"]
    rules = compressed["dictionary"]["rules"]
    provenance = compressed["dictionary"]["provenance"]
    nodes = []
    edges = []
    texts = {}
    for rule in rules:
        oid = rule["occurrence"]
        node_ids = {role: rule["source_expansion"][i] for i, role in enumerate(macro["roles"])}
        texts[oid] = {}
        for role in macro["roles"]:
            nid = node_ids[role]
            text = render_template(macro["templates"][role], rule["bindings"])
            if "{{" in text or "}}" in text:
                raise ValueError("unexpanded placeholder in %s/%s" % (oid, role))
            texts[oid][role] = text
            rs = macro["role_specs"][role]
            in_ports = [
                {"name": rule["port_map"][a], "type": t}
                for a, t in sorted(macro["interface"].get("in", {}).get(role, {}).items())
            ]
            out_ports = [
                {"name": rule["port_map"][a], "type": t}
                for a, t in sorted(macro["interface"].get("out", {}).get(role, {}).items())
            ]
            nodes.append({
                "id": nid,
                "role": role,
                "in_ports": in_ports,
                "out_ports": out_ports,
                "resource_family": rs["resource_family"],
                "verifier_hooks": list(rs["verifier_hooks"]),
                "source": copy.deepcopy(provenance[nid]),
            })
        edges += make_internal_edges(oid, macro["contract"]["order"], node_ids)
        edges += make_external_edges(oid, node_ids, macro["interface"], rule["port_map"])
    return {"nodes": nodes, "edges": edges}, texts


def verify_expansion(root: Path, candidate, graph, compressed):
    expanded, texts = expand_compressed(compressed)
    orig_nodes = graph["nodes"]
    orig_edges = graph["edges"]
    nodes_equal = canonical_bytes(expanded["nodes"]) == canonical_bytes(orig_nodes)
    edges_equal = canonical_bytes(expanded["edges"]) == canonical_bytes(orig_edges)
    checks = []
    all_bytes = True
    all_sha = True
    for occ in candidate["occurrences"]:
        for role in candidate["roles"]:
            nid = occ["nodes"][role]
            text = texts[occ["id"]][role]
            lines = doc_lines(root, occ["path"])
            src_ref = compressed["dictionary"]["provenance"][nid]
            orig = "".join(lines[src_ref["start"] - 1:src_ref["end"]])
            tb = text.encode("utf-8")
            ob = orig.encode("utf-8")
            bytes_equal = tb == ob
            exp_sha = sha256_bytes(tb)
            src_sha = sha256_bytes(ob)
            sha_eq = exp_sha == src_sha == src_ref["sha256"]
            all_bytes = all_bytes and bytes_equal
            all_sha = all_sha and sha_eq
            checks.append({
                "node_id": nid,
                "role": role,
                "source": copy.deepcopy(src_ref),
                "expanded_sha256": exp_sha,
                "original_sha256": src_sha,
                "bytes_equal": bytes_equal,
                "sha256_equal": sha_eq,
            })
    passed = nodes_equal and edges_equal and all_bytes and all_sha
    return {
        "pass": passed,
        "nodes_equal": nodes_equal,
        "edges_equal": edges_equal,
        "all_text_bytes_equal": all_bytes,
        "all_text_sha256_equal": all_sha,
        "checked_nodes": len(checks),
        "expanded_nodes_sha256": sha256_bytes(canonical_bytes(expanded["nodes"])),
        "original_nodes_sha256": sha256_bytes(canonical_bytes(orig_nodes)),
        "expanded_edges_sha256": sha256_bytes(canonical_bytes(expanded["edges"])),
        "original_edges_sha256": sha256_bytes(canonical_bytes(orig_edges)),
        "nodes": checks,
    }


def cost_model(candidate, graph, macro, compressed, texts):
    lookup = _lookup(graph)
    occ_costs = []
    total = 0
    for occ in candidate["occurrences"]:
        ids = {occ["nodes"][r] for r in candidate["roles"]}
        inline_nodes = []
        for n in graph["nodes"]:
            if n["id"] in ids:
                nn = copy.deepcopy(n)
                nn["text"] = texts[occ["id"]][n["role"]]
                inline_nodes.append(nn)
        inline_edges = [copy.deepcopy(e) for e in graph["edges"] if e["from"] in ids or e["to"] in ids]
        obj = {"nodes": inline_nodes, "edges": inline_edges}
        nbytes = len(canonical_bytes(obj))
        total += nbytes
        occ_costs.append({
            "occurrence": occ["id"],
            "inline_bytes": nbytes,
            "inline_sha256": sha256_bytes(canonical_bytes(obj)),
            "node_count": len(inline_nodes),
            "edge_count": len(inline_edges),
        })
    freq = len(occ_costs)
    l_macro = len(canonical_bytes(macro))
    l_compressed = len(canonical_bytes(compressed))
    l_rule = l_compressed - l_macro
    delta = total - l_macro - l_rule
    raw_text_total = sum(len(texts[occ["id"]][r].encode("utf-8")) for occ in candidate["occurrences"] for r in candidate["roles"])
    return {
        "definition": "L(x) = UTF-8 bytes of canonical JSON (ensure_ascii=False, sort_keys=True, separators=(',', ':')). L(g) is mean inline occurrence-subgraph bytes; each occurrence node carries its section text in the inline form. L(M_g)=macro canonical bytes; L(rule_g)=remaining compressed bytes (L(compressed)-L(M_g)). delta=freq*L(g)-L(M_g)-L(rule_g)=sum(inline occurrence bytes)-L(compressed). Reuse/Cut/Risk terms are not added.",
        "frequency": freq,
        "occurrences": occ_costs,
        "original_inline_bytes_total": total,
        "l_g_mean_bytes": round(total / freq, 3) if freq else 0,
        "freq_times_l_g_bytes": total,
        "l_macro_bytes": l_macro,
        "l_rule_bytes": l_rule,
        "l_compressed_bytes": l_compressed,
        "delta_bytes": delta,
        "delta_positive": delta > 0,
        "delta_ratio": round(delta / total, 6) if total else None,
        "raw_section_text_bytes_total": raw_text_total,
        "raw_text_only_delta_bytes": raw_text_total - l_compressed,
        "raw_text_only_positive": (raw_text_total - l_compressed) > 0,
        "sensitivity_note": "The primary delta is graph-level accounting: each inline occurrence includes node metadata plus section text. Counting only raw section-text bytes against the whole compressed representation is NOT positive here; do not read the primary delta as a pure-text compression ratio.",
    }


def public_evaluation(ev):
    out = copy.deepcopy({k: v for k, v in ev.items() if not k.startswith("_")})
    return out


def cmd_build(args):
    candidate = load_json(Path(args.candidate))
    graph = build_graph(ROOT, candidate)
    write_pretty(Path(args.out), graph)
    print(json.dumps({"built": str(Path(args.out)), "nodes": len(graph["nodes"]), "edges": len(graph["edges"]), "sha256": sha256_file(Path(args.out))}, ensure_ascii=False))
    return 0


def cmd_run(args):
    candidate = load_json(CANDIDATE_PATH)
    graph = load_json(GRAPH_PATH)
    ev = evaluate(ROOT, candidate, graph)
    outdir = Path(args.out_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    result = {
        "schema": "nf-p03-run-result/1-scratch",
        "task": "P-03 scratch-only section macro",
        "inputs": {
            "candidate_sha256": sha256_file(CANDIDATE_PATH),
            "section_graph_sha256": sha256_file(GRAPH_PATH),
            "harness_sha256": sha256_file(Path(__file__).resolve()),
        },
        **public_evaluation(ev),
    }
    if ev["dictionary_eligible"]:
        macro = ev["_macro"]
        compressed = compress_graph(graph, candidate, macro)
        expansion = verify_expansion(ROOT, candidate, graph, compressed)
        cost = cost_model(candidate, graph, macro, compressed, ev["_texts"])
        macro_bytes = write_canonical(outdir / "macro.canonical.json", macro)
        compressed_bytes = write_canonical(outdir / "compressed.canonical.json", compressed)
        result["expansion"] = expansion
        result["cost"] = cost
        result["digests"] = {
            "canonicalization": "json.dumps(ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')",
            "macro_sha256": sha256_bytes(macro_bytes),
            "macro_canonical_bytes": len(macro_bytes),
            "compressed_sha256": sha256_bytes(compressed_bytes),
            "compressed_canonical_bytes": len(compressed_bytes),
        }
        ok = expansion["pass"] and cost["delta_positive"]
    else:
        ok = False
    write_pretty(outdir / "result.json", result)
    print(json.dumps({
        "out_dir": str(outdir),
        "frequency": result["occurrences"]["frequency"],
        "dictionary_eligible": result["dictionary_eligible"],
        "admissions": {k: v["pass"] for k, v in result["admissions"].items()},
        "expansion_pass": result.get("expansion", {}).get("pass"),
        "delta_bytes": result.get("cost", {}).get("delta_bytes"),
    }, ensure_ascii=False))
    return 0 if ok else 1


def cmd_compare(args):
    d1, d2 = Path(args.dir1), Path(args.dir2)
    files1 = sorted(p.relative_to(d1).as_posix() for p in d1.rglob("*") if p.is_file())
    files2 = sorted(p.relative_to(d2).as_posix() for p in d2.rglob("*") if p.is_file())
    rows = []
    all_equal = files1 == files2
    for rel in sorted(set(files1) | set(files2)):
        b1 = (d1 / rel).read_bytes() if rel in files1 else None
        b2 = (d2 / rel).read_bytes() if rel in files2 else None
        eq = b1 is not None and b2 is not None and b1 == b2
        all_equal = all_equal and eq
        rows.append({
            "path": rel,
            "run1_sha256": sha256_bytes(b1) if b1 is not None else None,
            "run2_sha256": sha256_bytes(b2) if b2 is not None else None,
            "bytes": len(b1) if b1 is not None else None,
            "equal": eq,
        })
    bundle = hashlib.sha256()
    for row in rows:
        if row["equal"]:
            bundle.update((row["path"] + "\0" + row["run1_sha256"] + "\n").encode("utf-8"))
    obj = {
        "schema": "nf-p03-determinism/1-scratch",
        "dir1": str(args.dir1).replace("\\", "/"),
        "dir2": str(args.dir2).replace("\\", "/"),
        "file_count": len(rows),
        "files": rows,
        "equal": all_equal,
        "bundle_sha256": bundle.hexdigest(),
    }
    if args.out:
        write_pretty(Path(args.out), obj)
    print(json.dumps({"equal": all_equal, "file_count": len(rows), "bundle_sha256": bundle.hexdigest()}, ensure_ascii=False))
    return 0 if all_equal else 1


def _case_common(ev, texts, candidate):
    a = "".join(texts["c02a"][r] for r in candidate["roles"])
    b = "".join(texts["c03a"][r] for r in candidate["roles"])
    ratio = round(difflib.SequenceMatcher(None, a, b).ratio(), 6)
    return ratio


def cmd_negative(args):
    candidate = load_json(CANDIDATE_PATH)
    graph = load_json(GRAPH_PATH)
    outdir = Path(args.out_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    normal_macro, normal_texts, _ = build_macro(ROOT, candidate)
    results = []

    # N1: text is nearly identical, but c03a's port type and resource family differ.
    g1 = copy.deepcopy(graph)
    for n in g1["nodes"]:
        if n["id"] == "c03a.emit":
            for p in n["out_ports"]:
                if p["name"] == "c03_spec_ready":
                    p["type"] = "event{subdivisions:string,checked:number,tick:number}"
        if n["id"] == "c03a.produce":
            n["resource_family"] = "domain_pack_assets"
    ev1 = evaluate(ROOT, candidate, g1)
    sim = _case_common(ev1, ev1["_texts"], candidate)
    n1 = {
        "case": "N1",
        "name": "port_or_resource_mismatch",
        "purpose": "two near-identical section texts but a port type and resource_family differ; a text-similarity-only merge must be refused",
        "mutations": [
            "graph node c03a.emit out_port c03_spec_ready.type: event{subdivisions:number,...} -> event{subdivisions:string,...} (scratch annotation only; source text unchanged)",
            "graph node c03a.produce.resource_family: domain_pack_outputs -> domain_pack_assets",
        ],
        "text_similarity": sim,
        "text_only_would_merge": bool(sim >= 0.9 and ev1["occurrences"]["frequency"] >= 2),
        **public_evaluation(ev1),
        "rewritten": False,
    }
    n1["blocked"] = bool(not n1["dictionary_eligible"] and not n1["admissions"]["interface_stable"]["pass"])
    write_pretty(outdir / "N1_port_resource_mismatch.json", n1)
    results.append(n1)

    # N2: keep templates/text expansion intact, but drop emit's verifier requirement from the macro contract.
    m2 = copy.deepcopy(normal_macro)
    m2["contract"]["verifier_requirements"].pop("emit", None)
    ev2 = evaluate(ROOT, candidate, graph, macro_override=m2)
    compressed2 = compress_graph(graph, candidate, m2)
    exp2 = verify_expansion(ROOT, candidate, graph, compressed2)
    n2 = {
        "case": "N2",
        "name": "verifier_swallowed_after_text_expand",
        "purpose": "the candidate macro contract drops emit's verifier wiring; expand still reproduces every section byte-for-byte, but admission 3 (verification reachable) must FAIL and the macro must not be admitted",
        "mutations": [
            "macro.contract.verifier_requirements: remove the key emit (produce stays check32); templates, interface, rules and provenance unchanged",
        ],
        **public_evaluation(ev2),
        "diagnostic_expand_with_flawed_macro": exp2,
        "rewritten": False,
    }
    n2["blocked"] = bool(not n2["dictionary_eligible"] and not n2["admissions"]["verification_reachable"]["pass"] and exp2["pass"])
    write_pretty(outdir / "N2_verifier_swallowed.json", n2)
    results.append(n2)

    # N3: two occurrences share one internal node and that node has conflicting duplicate ports.
    g3 = copy.deepcopy(graph)
    c3 = copy.deepcopy(candidate)
    shared_id = "c02a.emit"
    for n in g3["nodes"]:
        if n["id"] == "c03a.emit":
            n["id"] = shared_id
        if n["id"] == shared_id:
            # duplicate an out-port name with a conflicting type on the shared node
            probe = [p for p in n["out_ports"] if p["name"] == "c02_spec_ready"]
            if probe and not any(p["name"] == "c02_spec_ready" and p["type"].endswith("string,checked:number,tick:number}") for p in n["out_ports"]):
                n["out_ports"].append({"name": "c02_spec_ready", "type": "event{subdivisions:string,checked:number,tick:number}"})
    for occ in c3["occurrences"]:
        if occ["id"] == "c03a":
            occ["nodes"]["emit"] = shared_id
            occ["port_map"]["ready"] = "c02_spec_ready"
            occ["port_map"]["conflict"] = "c02_spec_conflict"
    ev3 = evaluate(ROOT, c3, g3)
    n3 = {
        "case": "N3",
        "name": "shared_internal_node_and_port_conflict",
        "purpose": "two occurrences share an internal node and its port list has a duplicate conflicting-type name; both occurrences must be invalidated, not counted, and not rewritten",
        "mutations": [
            "graph node c03a.emit.id -> c02a.emit (same internal node now referenced by both occurrences)",
            "candidate c03a.nodes.emit -> c02a.emit; c03a.port_map ready/conflict -> c02_spec_ready/c02_spec_conflict",
            "shared c02a.emit out_ports appended duplicate name c02_spec_ready with event{subdivisions:string,...} (conflicting type)",
        ],
        **public_evaluation(ev3),
        "rewritten": False,
    }
    n3["blocked"] = bool(n3["occurrences"]["frequency"] == 0 and not n3["dictionary_eligible"] and n3["occurrences"]["conflicts"])
    write_pretty(outdir / "N3_internal_conflict.json", n3)
    results.append(n3)

    summary = {
        "schema": "nf-p03-negatives-summary/1-scratch",
        "case_count": len(results),
        "cases": [
            {
                "case": r["case"], "name": r["name"], "blocked_as_expected": r["blocked"],
                "frequency": r["occurrences"]["frequency"],
                "admission_pass": {k: v["pass"] for k, v in r["admissions"].items()},
                "dictionary_eligible": r["dictionary_eligible"],
                "rewritten": r["rewritten"],
                **({"text_similarity": r["text_similarity"], "text_only_would_merge": r["text_only_would_merge"]} if r["case"] == "N1" else {}),
                **({"diagnostic_expand_pass": r["diagnostic_expand_with_flawed_macro"]["pass"]} if r["case"] == "N2" else {}),
            }
            for r in results
        ],
        "all_blocked_as_expected": all(r["blocked"] for r in results),
    }
    write_pretty(outdir / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["all_blocked_as_expected"] else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--candidate", default=str(CANDIDATE_PATH))
    b.add_argument("--out", default=str(GRAPH_PATH))
    b.set_defaults(func=cmd_build)
    r = sub.add_parser("run")
    r.add_argument("--out-dir", required=True)
    r.set_defaults(func=cmd_run)
    c = sub.add_parser("compare")
    c.add_argument("dir1")
    c.add_argument("dir2")
    c.add_argument("--out", default=None)
    c.set_defaults(func=cmd_compare)
    n = sub.add_parser("negative")
    n.add_argument("--out-dir", required=True)
    n.set_defaults(func=cmd_negative)
    args = ap.parse_args()
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
