"""Lower cited decisions to the existing graph/2 and md-spec/1 contracts."""
from __future__ import annotations

import re

from jsonschema import Draft202012Validator

from .. import core, schemas
from ..canonical import digest, loads_strict
from ..paths import repo_root
from .astra import response_schema
from .corpus import locate, read

PACK = "app/android/app/src/main/assets/creator-pack/modules"


def catalog() -> dict:
    result = {}
    for name in ("mod-brief", "mod-slice", "mod-longform", "mod-checklist"):
        module = loads_strict(read(repo_root(), f"{PACK}/{name}.json"))
        if module.get("id") != name or schemas.validate("nf-module", module):
            raise ValueError(f"catalog: check {name} against nf-module/1")
        result[name] = {"id": name, "version": module["version"], "digest": digest(module)}
    return result


def check_report(op: str, request: dict) -> dict:
    report = core.call_ok(op, request)
    # validate ops can exit 0 with verdict=fail.
    if report.get("verdict") != "pass":
        raise ValueError(f"{op}: resolve validation issues before confirmation: {report.get('issues')}")
    return report


def evidence_for(body, chunks, manifest):
    error = next(Draft202012Validator(response_schema()).iter_errors(body), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message}. Use only PlanProposal fields")
    anchors = {}
    groups = ("modules", "slots", "inputs", "gates", "acceptance", "conflicts")
    rows = [("goal", body["goal"])]
    for key in groups:
        rows.extend((f"{key}[{i}]", obj) for i, obj in enumerate(body[key]))
    for field, obj in rows:
        for key, value in obj.items():
            if isinstance(value, str) and (not value.strip() or re.search(r"[\x00-\x1f]", value)):
                raise ValueError(f"{field}.{key}: use nonblank single-line text")
        refs = obj["evidence"]
        if not refs:
            raise ValueError(f"{field}: add evidence or move this judgment to unsupported/open_questions")
        anchors[field] = [locate(ref, chunks, manifest, field) for ref in refs]
        # Different decisions may legitimately cite the same sentence.
        spans = {(a["sha256"], a["start"], a["end"]) for a in anchors[field]}
        if len(spans) != len(refs):
            raise ValueError(f"{field}: remove duplicate anchors for this decision")
        if field.startswith("inputs[") and len(refs) != 1:
            raise ValueError(f"{field}: select exactly one original quote per input")
        elif field.startswith("conflicts[") and len(spans) < 2:
            raise ValueError(f"{field}: cite both sides of the conflict")
    return anchors


def _unique(values, field):
    values = list(values)
    if len(set(values)) != len(values):
        raise ValueError(f"conflicting {field}: remove duplicate ids or bindings")
    return set(values)


def _spec(body):
    sections, slots = [], []
    used = set()
    criteria = _unique((a["id"] for a in body["acceptance"]), "acceptance")
    _unique((s["name"] for s in body["slots"]), "section names")
    for i, slot in enumerate(body["slots"], 1):
        sid, name = slot["id"], slot["name"]
        if not re.fullmatch(r"[\w][\w ,:()/'-]{0,79}", name) or name != name.strip():
            raise ValueError(f"{sid}: provide a short plain section name")
        refs = _unique(slot["acceptance"], f"{sid}.acceptance")
        if not refs or not refs <= criteria:
            raise ValueError(f"{sid}: reference a defined acceptance id, unknown ids {sorted(refs - criteria)}")
        used.update(refs)
        section = f"SEC-{i:02}"
        sections.append({"id": section, "title": name, "order": i, "required": True, "slots": [sid]})
        slots.append({"id": sid, "name": name, "section": section, "kind": "text", "required": True,
                      "constraints": [{"op": "non_empty"}], "examples": [], "acceptance": slot["acceptance"]})
    if used != criteria:
        raise ValueError(f"acceptance: attach unused criteria {sorted(criteria - used)} to slots")
    return {"schema": "nf-md-spec/1", "id": "specforge-spec", "version": "1.0.0",
            "domain": "techdoc", "title": body["goal"]["title"], "heading_level": 2,
            "sections": sections, "slots": slots, "constraints": [], "references": [],
            "acceptance": [{"id": a["id"], "description": a["description"], "severity": "error"}
                           for a in body["acceptance"]]}


def project(body, modules, version):
    spec = _spec(body)
    slots = [s["id"] for s in spec["slots"]]
    expected = _unique(slots, "slots")
    bound = _unique((i["slot"] for i in body["inputs"]), "inputs")
    outputs = _unique((s for m in body["modules"] for s in m["outputs"]), "module outputs")
    if not expected or expected != bound or expected != outputs:
        raise ValueError(f"slots: require one input and producer per slot. Check inputs {sorted(expected ^ bound)} "
                         f"and module outputs {sorted(expected ^ outputs)}")
    producers = {s: m["id"] for m in body["modules"] for s in m["outputs"]}
    nodes = [{"id": "N01", "kind": "stage", "title": spec["title"], "ports": {"in": [], "out": slots}}]
    edges = []

    def connect(source, target, slot):
        edges.append({"id": f"E{len(edges) + 1:02}", "type": "data", "from": source, "to": target,
                      "from_port": slot, "to_port": slot})

    covered = set()
    for item in body["modules"] + body["gates"]:
        nid, deps = item["id"], item["inputs"]
        unknown = _unique(deps, f"{nid}.inputs") - expected
        if unknown:
            raise ValueError(f"{nid}.inputs: replace dangling slot references {sorted(unknown)}")
        for slot in deps:
            connect(producers[slot], nid, slot)
        if "module_ref" in item:
            ref, produced = item["module_ref"], item["outputs"]
            if ref not in modules or not produced:
                raise ValueError(f"{nid}: select a catalog module and declare outputs")
            if set(deps) & set(produced):
                raise ValueError(f"{nid}: break self dependency cycle in module inputs")
            for slot in produced:
                connect("N01", nid, slot)
            nodes.append({"id": nid, "kind": "module", "title": ref, "module_ref": modules[ref],
                          "ports": {"in": produced + deps, "out": produced}})
        else:
            if not deps:
                raise ValueError(f"{nid}: gate must cover at least one slot")
            covered.update(deps)
            nodes.append({"id": nid, "kind": "gate", "title": item["prompt"],
                          "gate": {"prompt": item["prompt"], "block_on": "always"},
                          "ports": {"in": deps, "out": []}})
    if covered != expected:
        raise ValueError(f"gate coverage: add blocking gates for {sorted(expected - covered)}")
    _unique((n["id"] for n in nodes), "nodes")
    graph = {"schema": "nf-pipeline-graph/2", "id": "specforge-assembly", "version": "1.0.0",
             "mode": "pro", "title": spec["title"], "nodes": nodes, "edges": edges, "weights": {},
             "params": {"proposal_digest": version}, "settings": {"required_stages": ["N01"], "seed": 0}}
    check_report("spec-validate", {"spec": spec})
    check_report("graph-typecheck", {"graph": graph})
    return graph, spec
