#!/usr/bin/env python3
"""P-02 scratch-only slot-level evidence-support critique harness.

Reads a frozen weight vector, a real nf-slot-task fixture, scratch context_refs
and candidate proposals. It reuses desktop/src/core/grounding.py and the
production slot-task-submit core op, then writes a deterministic
"slot-critique/1" scratch result. It never writes to the repo's production
schemas, gates, fixtures, baseline or tests list, and it never calls a model.

Exit codes for --case: 0 = accepted, 1 = human_review or rejected (fail-closed).
--all is a suite/meta-test: it exits 0 only when every fixed expectation holds.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


HERE = Path(__file__).resolve().parent


def find_repo(start: Path) -> Path:
    for p in [start, *start.parents]:
        if (p / "desktop" / "src" / "core" / "grounding.py").is_file():
            return p
    raise RuntimeError("cannot locate NinFenz repo root")


REPO = find_repo(HERE)
GROUNDING = REPO / "desktop" / "src" / "core" / "grounding.py"
CORE = REPO / "app" / "core" / "target" / "debug" / "nf-app-core.exe"
TASK_PATH = REPO / "app" / "fixtures" / "context-manifests" / "task.json"
TASK_ROOT = REPO / "app" / "fixtures" / "context-manifests" / "root"
WEIGHTS_PATH = HERE / "weights_frozen.json"
WEIGHTS_LOCK = HERE / "weights_frozen.sha256"
CONTEXT_PATH = HERE / "fixture" / "context_refs.json"
CASES_DIR = HERE / "fixture" / "cases"
EXPECTATIONS_PATH = HERE / "fixture" / "expectations.json"
ALLOWED_LABELS = ("supported", "partial", "unsupported")
ALLOWED_DECISIONS = ("accepted", "human_review", "rejected")
CHECK_KEYS = ("id", "kind", "verdict", "path", "message")


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_text(text: str) -> str:
    return sha_bytes(text.encode("utf-8"))


def sha_file(path: Path) -> str:
    return sha_bytes(path.read_bytes())


def sha_obj(obj: Any) -> str:
    return sha_bytes(canonical(obj))


def pretty_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return path.name


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_grounding():
    spec = importlib.util.spec_from_file_location("p02_grounding", GROUNDING)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load grounding.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GROUND = load_grounding()


def load_weights() -> tuple[dict[str, Any], str]:
    raw = WEIGHTS_PATH.read_bytes()
    digest = sha_bytes(raw)
    lock_token = WEIGHTS_LOCK.read_text(encoding="utf-8").strip().split()[0]
    if lock_token != digest:
        raise RuntimeError("weights_frozen.json digest does not match weights_frozen.sha256")
    weights = json.loads(raw.decode("utf-8"))
    if weights.get("schema") != "p02-slot-critique-weights/1" or weights.get("frozen_before_run") is not True:
        raise RuntimeError("weights file is not a frozen p02-slot-critique-weights/1 document")
    if list(weights.get("components", [])) != ["schema_fit", "evidence_match", "constraint_ok"]:
        raise RuntimeError("unexpected weight component order")
    w = weights["weights"]
    if abs(sum(float(v) for v in w.values()) - 1.0) > 1e-12:
        raise RuntimeError("weights must sum to 1")
    return weights, digest


def load_context_refs() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], bool]:
    doc = load_json(CONTEXT_PATH)
    if doc.get("schema") != "p02-slot-critique-context-refs/1":
        raise RuntimeError("bad context_refs fixture schema")
    refs = doc.get("refs")
    if not isinstance(refs, list) or not refs:
        raise RuntimeError("context_refs fixture has no refs")
    seen: set[str] = set()
    all_valid = True
    by_id: dict[str, dict[str, Any]] = {}
    for ref in refs:
        ok = (
            isinstance(ref, dict)
            and isinstance(ref.get("ref_id"), str) and bool(ref["ref_id"])
            and isinstance(ref.get("chunk_id"), str) and bool(ref["chunk_id"])
            and isinstance(ref.get("text"), str) and bool(ref["text"])
            and isinstance(ref.get("digest"), str) and ref["digest"] == sha_text(ref["text"])
            and ref["ref_id"] not in seen
        )
        if isinstance(ref, dict) and isinstance(ref.get("ref_id"), str):
            if ref["ref_id"] in seen:
                ok = False
            seen.add(ref["ref_id"])
            by_id[ref["ref_id"]] = {**ref, "_valid": ok}
        else:
            ok = False
        all_valid = all_valid and ok
    return refs, by_id, all_valid


def make_check(check_id: str, kind: str, verdict: str, path: str, message: str) -> dict[str, str]:
    if verdict not in ("pass", "fail"):
        raise RuntimeError("bad verdict")
    c = {"id": check_id, "kind": kind, "verdict": verdict, "path": path, "message": message}
    if len(check_id) > 80 or len(kind) > 80 or not message or not path:
        raise RuntimeError("check shape out of nf-slot-task-submission check bounds")
    if tuple(c.keys()) != CHECK_KEYS:
        raise RuntimeError("check keys must be exactly id/kind/verdict/path/message")
    return c


class Harness:
    def __init__(self) -> None:
        self.weights, self.weights_digest = load_weights()
        self.task = load_json(TASK_PATH)
        self.refs, self.refs_by_id, self.context_valid = load_context_refs()
        self.core_cache: dict[str, tuple[dict[str, Any] | None, str | None]] = {}
        self.impl = {
            "harness_path": rel(Path(__file__)),
            "harness_sha256": sha_file(Path(__file__)),
            "grounding_path": rel(GROUNDING),
            "grounding_sha256": sha_file(GROUNDING),
            "grounding_default_threshold": GROUND.DEFAULT_THRESHOLD,
            "core_path": rel(CORE),
            "core_sha256": sha_file(CORE),
            "task_path": rel(TASK_PATH),
            "task_sha256": sha_file(TASK_PATH),
            "task_root": rel(TASK_ROOT),
            "weights_path": rel(WEIGHTS_PATH),
            "weights_sha256": self.weights_digest,
        }

    def slot_task_submit(self, output: Any) -> tuple[dict[str, Any] | None, str | None]:
        key = sha_obj(output)
        if key in self.core_cache:
            return self.core_cache[key]
        req = {"root": str(TASK_ROOT), "task": self.task, "output": output}
        try:
            proc = subprocess.run(
                [str(CORE), "slot-task-submit", "--in", "-"],
                input=canonical(req), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=120, check=False,
            )
            env = json.loads(proc.stdout.decode("utf-8"))
            result = env.get("result") if isinstance(env, dict) else None
            if not (isinstance(result, dict) and result.get("schema") == "nf-slot-task-submission/1"):
                err = "production core returned no nf-slot-task-submission/1 (process rc=%s)" % proc.returncode
                self.core_cache[key] = (None, err)
            else:
                self.core_cache[key] = (result, None)
        except Exception as exc:  # noqa: BLE001 - fail closed, record why
            self.core_cache[key] = (None, "production core invocation failed: %s" % exc)
        return self.core_cache[key]

    def evaluate(self, case: dict[str, Any]) -> dict[str, Any]:
        output = case.get("output")
        proposals = case.get("proposals")
        if not isinstance(proposals, list) or not proposals:
            raise RuntimeError("case %r has no proposals" % case.get("case"))
        base, base_err = self.slot_task_submit(output)
        base_checks: list[dict[str, str]] = []
        if base is not None:
            for c in base.get("checks") or []:
                base_checks.append(make_check(
                    str(c.get("id")), str(c.get("kind")), str(c.get("verdict")),
                    str(c.get("path")), str(c.get("message")),
                ))
        issues = (base or {}).get("issues") or []
        codes = {i.get("code") for i in issues if isinstance(i, dict)}
        schema_fit = 1.0 if base is not None and "NF-STASK-020" not in codes else 0.0
        constraint_ok = 1.0 if base is not None and "NF-STASK-021" not in codes else 0.0
        acceptance_ok = 1.0 if base is not None and "NF-STASK-022" not in codes else 0.0

        checks: list[dict[str, str]] = list(base_checks)
        if base is None:
            checks.append(make_check(
                "critique:slot_task_submit", "slot_task_submit", "fail", "$",
                "production slot-task-submit produced no result: %s" % (base_err or "unknown"),
            ))
        checks.append(make_check(
            "critique:context_refs", "evidence_context", "pass" if self.context_valid else "fail", "$.context_refs",
            "verified %d context_refs: digest == sha256(text), ref_id unique" % len(self.refs)
            if self.context_valid else "context_refs fixture failed digest/id integrity; fail-closed",
        ))

        w = self.weights
        w_schema = float(w["weights"]["schema_fit"])
        w_evidence = float(w["weights"]["evidence_match"])
        w_constraint = float(w["weights"]["constraint_ok"])
        ev_rules = w["evidence"]
        cite_re = re.compile(ev_rules["citation_strip_regex"])
        support_min = float(ev_rules["supported_min_overlap"])
        partial_min = float(ev_rules["partial_min_overlap"])

        claim_text = ""
        if isinstance(output, dict) and isinstance(output.get("text"), str):
            claim_text = output["text"]
        claim_text = cite_re.sub("", claim_text)

        slots: list[dict[str, Any]] = []
        slot_decisions: list[str] = []
        default_slot = ((self.task.get("slot") or {}).get("unit_id") if isinstance(self.task.get("slot"), dict) else None) or "slot"
        for i, prop in enumerate(proposals):
            if not isinstance(prop, dict):
                raise RuntimeError("proposal #%d is not an object" % i)
            slot_name = prop.get("slot") if isinstance(prop.get("slot"), str) and prop.get("slot") else default_slot
            ev_raw = prop.get("evidence") if isinstance(prop.get("evidence"), dict) else None
            ev_present = ev_raw is not None
            ref_id = ev_raw.get("ref_id") if ev_present else None
            quote = ev_raw.get("quote") if ev_present else None
            qdig = ev_raw.get("quote_digest") if ev_present else None
            ref = self.refs_by_id.get(ref_id) if isinstance(ref_id, str) else None
            evidence_ref_ok = bool(ref is not None and ref.get("_valid") and self.context_valid)
            quote_located = bool(
                isinstance(quote, str) and quote and ref is not None and isinstance(ref.get("text"), str) and quote in ref["text"]
            )
            actual_qdig = sha_text(quote) if isinstance(quote, str) and quote else None
            quote_digest_ok = bool(
                isinstance(qdig, str) and actual_qdig is not None and qdig == actual_qdig
            )
            evidence_valid = ev_present and evidence_ref_ok and quote_located and quote_digest_ok
            if evidence_valid:
                raw_match = float(GROUND.overlap(claim_text, quote))
                evidence_match = round(max(0.0, min(1.0, raw_match)), 6)
            else:
                evidence_match = 0.0
            if not evidence_valid:
                label = "unsupported"
            elif evidence_match >= support_min:
                label = "supported"
            elif evidence_match >= partial_min:
                label = "partial"
            else:
                label = "unsupported"
            score = round(w_schema * schema_fit + w_evidence * evidence_match + w_constraint * constraint_ok, 6)
            if label == "unsupported":
                slot_decision = "rejected"
            elif schema_fit != 1.0 or constraint_ok != 1.0 or acceptance_ok != 1.0:
                slot_decision = "rejected"
            elif label == "partial":
                slot_decision = "human_review"
            elif label == "supported":
                slot_decision = "accepted"
            else:
                slot_decision = "rejected"
            slot_decisions.append(slot_decision)

            if ev_present:
                evidence_out: dict[str, Any] | None = {
                    "ref_id": ref_id,
                    "quote": quote if isinstance(quote, str) else None,
                    "quote_digest": qdig if isinstance(qdig, str) else None,
                }
            else:
                evidence_out = None
            slot_record = {
                "slot": slot_name,
                "label": label,
                "evidence": evidence_out,
                "signals": {
                    "evidence_match": evidence_match,
                    "schema_fit": schema_fit,
                    "constraint_ok": constraint_ok,
                },
                "score": score,
            }
            slots.append(slot_record)

            base_path = "$.slots[%d]" % i
            checks.append(make_check(
                "critique:%s:evidence_present" % slot_name, "evidence_present",
                "pass" if ev_present else "fail", base_path + ".evidence",
                ("evidence object present (ref_id=%s)" % ref_id) if ev_present else "evidence missing; fail-closed rejection",
            ))
            checks.append(make_check(
                "critique:%s:evidence_ref" % slot_name, "evidence_ref",
                "pass" if evidence_ref_ok else "fail", base_path + ".evidence.ref_id",
                ("ref_id %s resolves to %s and context digest matches sha256(text)" % (ref_id, ref.get("chunk_id")))
                if evidence_ref_ok else "ref_id missing/unknown or referenced context digest mismatch",
            ))
            checks.append(make_check(
                "critique:%s:quote_located" % slot_name, "quote_located",
                "pass" if quote_located else "fail", base_path + ".evidence.quote",
                ("quote found verbatim in %s (%s)" % (ref_id, ref.get("chunk_id")))
                if quote_located else "quote missing or not a verbatim substring of the referenced context text",
            ))
            if quote_digest_ok:
                qmsg = "quote_digest matches sha256(quote)"
            else:
                qmsg = "quote_digest mismatch: given=%s actual=%s" % (
                    qdig if isinstance(qdig, str) and qdig else "missing",
                    actual_qdig if actual_qdig else "missing",
                )
            checks.append(make_check(
                "critique:%s:quote_digest" % slot_name, "quote_digest",
                "pass" if quote_digest_ok else "fail", base_path + ".evidence.quote_digest", qmsg,
            ))
            claimed_label = prop.get("label")
            label_ok = isinstance(claimed_label, str) and claimed_label in ALLOWED_LABELS and claimed_label == label
            checks.append(make_check(
                "critique:%s:label" % slot_name, "critique_label",
                "pass" if label_ok else "fail", base_path + ".label",
                "claimed label=%s; computed label=%s (evidence_match=%.6f)" % (
                    claimed_label if isinstance(claimed_label, str) else "missing", label, evidence_match,
                ),
            ))
            if "score" in prop:
                claimed_score = prop.get("score")
                score_ok = (
                    isinstance(claimed_score, (int, float)) and not isinstance(claimed_score, bool)
                    and abs(float(claimed_score) - score) <= 1e-6
                )
                checks.append(make_check(
                    "critique:%s:score" % slot_name, "critique_score",
                    "pass" if score_ok else "fail", base_path + ".score",
                    "claimed score=%s; recomputed score=%.6f from frozen weights; claimed score is not trusted" % (
                        claimed_score, score,
                    ),
                ))
            if "claimed_decision" in prop:
                claimed_decision = prop.get("claimed_decision")
                decision_ok = claimed_decision == slot_decision
                checks.append(make_check(
                    "critique:%s:decision" % slot_name, "critique_mapping",
                    "pass" if decision_ok else "fail", base_path + ".claimed_decision",
                    "claimed decision=%s; mapped decision=%s" % (claimed_decision, slot_decision),
                ))

        if not slots or any(d == "rejected" for d in slot_decisions):
            decision = "rejected"
        elif any(d == "human_review" for d in slot_decisions):
            decision = "human_review"
        else:
            decision = "accepted"
        checks_pass = all(c["verdict"] == "pass" for c in checks)
        if decision == "accepted" and not checks_pass:
            decision = "rejected"
        accepted = bool(decision == "accepted" and checks_pass)
        exit_code = 0 if accepted else 1

        submission_task_id = base.get("task_id") if base else None
        submission_task_digest = base.get("task_digest") if base else None
        doc: dict[str, Any] = {
            "schema": "slot-critique/1",
            "case": case.get("case"),
            "description": case.get("description"),
            "task_ref": {
                "source_path": rel(TASK_PATH),
                "source_sha256": sha_file(TASK_PATH),
                "task_id": submission_task_id,
                "task_digest": submission_task_digest,
                "slot": self.task.get("slot"),
            },
            "implementation": self.impl,
            "weights": self.weights,
            "weights_sha256": self.weights_digest,
            "context_refs": self.refs,
            "context_refs_valid": self.context_valid,
            "proposal": {"output": output, "slots": proposals},
            "slots": slots,
            "checks": checks,
            "decision": decision,
            "accepted": accepted,
            "exit_code": exit_code,
            "slot_task_submission": base,
        }
        if base is None:
            doc["slot_task_submission_error"] = base_err
        doc["result_digest"] = sha_obj(doc)
        return doc


def compare_expectation(result: dict[str, Any], expected: dict[str, Any]) -> list[str]:
    mismatches: list[str] = []
    observed = {
        "decision": result.get("decision"),
        "accepted": result.get("accepted"),
        "exit_code": result.get("exit_code"),
        "labels": [s.get("label") for s in result.get("slots") or []],
        "signals": [s.get("signals") for s in result.get("slots") or []],
        "scores": [s.get("score") for s in result.get("slots") or []],
        "failed_check_ids": [c.get("id") for c in result.get("checks") or [] if c.get("verdict") == "fail"],
    }
    for key, want in expected.items():
        got = observed.get(key)
        if got != want:
            mismatches.append("%s: expected %r, got %r" % (key, want, got))
    return mismatches


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def cmd_case(h: Harness, name: str, out: str | None) -> int:
    path = CASES_DIR / (name + ".json")
    if not path.is_file():
        raise RuntimeError("unknown case %r (no %s)" % (name, path))
    case = load_json(path)
    result = h.evaluate(case)
    text = pretty_json(result)
    if out:
        write_text(Path(out), text)
    else:
        sys.stdout.write(text)
    return int(result["exit_code"])


def cmd_all(h: Harness, out_dir: Path) -> int:
    expectations = load_json(EXPECTATIONS_PATH)
    case_paths = sorted(CASES_DIR.glob("*.json"))
    rows: list[dict[str, Any]] = []
    all_met = True
    for path in case_paths:
        case = load_json(path)
        name = case.get("case") or path.stem
        result = h.evaluate(case)
        text = pretty_json(result)
        target = out_dir / (name + ".json")
        write_text(target, text)
        expected = expectations.get(name)
        mismatches = ["no fixed expectation"] if expected is None else compare_expectation(result, expected)
        met = not mismatches
        all_met = all_met and met
        rows.append({
            "case": name,
            "decision": result["decision"],
            "accepted": result["accepted"],
            "exit_code": result["exit_code"],
            "labels": [s["label"] for s in result["slots"]],
            "scores": [s["score"] for s in result["slots"]],
            "failed_check_ids": [c["id"] for c in result["checks"] if c["verdict"] == "fail"],
            "expectation_met": met,
            "expectation_mismatches": mismatches,
            "result_sha256": sha_bytes(text.encode("utf-8")),
        })
    summary: dict[str, Any] = {
        "schema": "p02-slot-critique-run-summary/1",
        "case_count": len(rows),
        "all_expectations_met": all_met,
        "cases": rows,
        "weights_sha256": h.weights_digest,
        "harness_sha256": h.impl["harness_sha256"],
        "grounding_sha256": h.impl["grounding_sha256"],
    }
    summary["summary_digest"] = sha_obj(summary)
    write_text(out_dir / "summary.json", pretty_json(summary))
    brief = {
        "case_count": len(rows), "all_expectations_met": all_met,
        "cases": [{k: row[k] for k in ("case", "decision", "exit_code", "labels", "scores", "expectation_met")} for row in rows],
        "summary_digest": summary["summary_digest"],
    }
    sys.stdout.write(json.dumps(brief, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    if not all_met:
        for row in rows:
            if not row["expectation_met"]:
                sys.stderr.write("EXPECTATION FAILED %s: %s\n" % (row["case"], "; ".join(row["expectation_mismatches"])))
    return 0 if all_met else 2


def tree_files(root: Path) -> dict[str, Path]:
    return {p.relative_to(root).as_posix(): p for p in sorted(root.rglob("*")) if p.is_file()}


def cmd_compare(left: Path, right: Path, out: str | None) -> int:
    lf, rf = tree_files(left), tree_files(right)
    names = sorted(set(lf) | set(rf))
    files: list[dict[str, Any]] = []
    equal = True
    for name in names:
        lh = sha_file(lf[name]) if name in lf else None
        rh = sha_file(rf[name]) if name in rf else None
        ok = lh is not None and rh is not None and lh == rh
        equal = equal and ok
        files.append({"path": name, "left_sha256": lh, "right_sha256": rh, "equal": ok})
    def lab(p: Path) -> str:
        try:
            return p.resolve().relative_to(HERE).as_posix()
        except ValueError:
            return p.as_posix()
    doc = {
        "schema": "p02-slot-critique-determinism/1",
        "left": lab(left),
        "right": lab(right),
        "equal": equal,
        "file_count": len(files),
        "files": files,
    }
    doc["determinism_digest"] = sha_obj(doc)
    text = pretty_json(doc)
    if out:
        write_text(Path(out), text)
    else:
        sys.stdout.write(text)
    sys.stdout.write(json.dumps({"equal": equal, "file_count": len(files), "left": lab(left), "right": lab(right)}, ensure_ascii=False, sort_keys=True) + "\n")
    return 0 if equal else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="P-02 scratch-only slot critique harness")
    ap.add_argument("--case", help="run one fixture case; exit 0 accepted, 1 non-accepted")
    ap.add_argument("--all", action="store_true", help="run all cases, write result files + summary, check fixed expectations")
    ap.add_argument("--out-dir", help="output directory for --all")
    ap.add_argument("--out", help="output file for --case or --compare")
    ap.add_argument("--compare", nargs=2, metavar=("LEFT", "RIGHT"), help="compare two result directories byte-for-byte")
    args = ap.parse_args(argv)
    modes = int(bool(args.case)) + int(bool(args.all)) + int(bool(args.compare))
    if modes != 1:
        ap.error("choose exactly one of --case, --all, --compare")
    if args.all:
        if not args.out_dir:
            ap.error("--all needs --out-dir")
        return cmd_all(Harness(), Path(args.out_dir))
    if args.case:
        return cmd_case(Harness(), args.case, args.out)
    return cmd_compare(Path(args.compare[0]), Path(args.compare[1]), args.out)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - fail closed with a short diagnostic
        sys.stderr.write("P02 harness error: %s\n" % exc)
        raise SystemExit(2)
