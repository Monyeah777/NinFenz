"""One-shot stale plan sweep over a directory of saved closure plans."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import core
from .errors import AppError, envelope_from_core

SWEEP_SCHEMA = "nf-port-plan-sweep/1"
CLOSURE_SCHEMA = "nf-port-closure-plan/1"


def sweep(directory: Any, *, root: str | None = None, providers: Any = None,
          contracts: Any = None) -> dict:
    """Recompute every saved closure plan in a directory against the current runtime.

    Read-only: never writes, moves or rewrites plan files. Non-closure JSON files are
    reported in ignored (template/order/batch plans need their own inputs to recompute).
    Stale plans carry the refreshed_plan from core port-plan-stale so a caller can
    persist and re-dispatch it without recomputing.
    """
    base = Path(directory).expanduser()
    if not base.is_dir():
        raise AppError("NF-E-003", message="plan sweep 需要存在的目录: %s" % directory,
                       fix="--dir 指向保存 closure plan JSON 的目录")
    base = base.resolve()
    plans: list[dict] = []
    stale: list[str] = []
    fresh: list[str] = []
    ignored: list[dict] = []
    errors: list[dict] = []
    files = sorted(p for p in base.iterdir() if p.is_file() and p.suffix.lower() == ".json")
    for path in files:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            errors.append({"file": path.name, "message": "not valid JSON: %s" % exc})
            continue
        if not isinstance(doc, dict) or doc.get("schema") != CLOSURE_SCHEMA:
            schema = doc.get("schema") if isinstance(doc, dict) else None
            ignored.append({"file": path.name, "reason": "not a closure plan (schema=%r)" % (schema,)})
            continue
        probe: dict[str, Any] = {"previous": doc}
        if root:
            probe["root"] = root
        if providers is not None:
            probe["providers"] = providers
        if contracts is not None:
            probe["contracts"] = contracts
        env = core.call("port-plan-stale", probe)
        err = envelope_from_core(env)
        if err is not None:
            errors.append({"file": path.name, "message": str(err)})
            continue
        diff = env.get("result") or {}
        is_stale = diff.get("stale") is not False
        entry = {
            "file": path.name,
            "plan_schema": doc.get("schema"),
            "plan_digest": doc.get("plan_digest"),
            "reachable": doc.get("reachable") is True,
            "stale": is_stale,
            "current_plan_digest": diff.get("current_plan_digest"),
            "stale_branches": diff.get("stale_branches") or [],
            "refreshed_plan": diff.get("refreshed_plan") if is_stale else None,
        }
        plans.append(entry)
        (stale if is_stale else fresh).append(path.name)
    return {"schema": SWEEP_SCHEMA, "directory": str(base), "scanned": len(files),
            "evaluated": len(plans), "stale": stale, "fresh": fresh, "plans": plans,
            "ignored": ignored, "errors": errors}
