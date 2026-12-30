"""One-shot stale plan sweep over saved route plans in a directory."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from . import core
from .errors import AppError, envelope_from_core

SWEEP_SCHEMA = "nf-port-plan-sweep/1"
CLOSURE_SCHEMA = "nf-port-closure-plan/1"

PLAN_INPUT_KEYS: dict[str, tuple[str, ...]] = {
    "nf-template-route-plan/1": ("template",),
    "nf-order-route-plan/1": ("order",),
    "nf-order-batch-route-plan/1": ("batch", "orders"),
}
EXTRA_FLAGS = ("allow_write", "allow_degraded")


def sweep(directory: Any, *, root: str | None = None, providers: Any = None,
          contracts: Any = None, inputs: Any = None) -> dict:
    """Recompute saved route plans in a directory against the current runtime.

    Read-only: never writes, moves or rewrites plan files. Closure plans carry all
    their own inputs. Template/order/batch plans need their template/order/batch
    objects supplied through inputs: a mapping of file name to an object with
    template, or order, or batch+orders, optionally with allow_write/allow_degraded.
    Missing or unsupported inputs are reported as ignored; malformed inputs as errors.
    Stale plans carry the refreshed_plan from core port-plan-stale so a caller can
    persist and re-dispatch it without recomputing.
    """
    base = Path(directory).expanduser()
    if not base.is_dir():
        raise AppError("NF-E-003", message="plan sweep 需要存在的目录: %s" % directory,
                       fix="--dir 指向保存路由 plan JSON 的目录")
    if inputs is not None and not isinstance(inputs, dict):
        raise AppError("NF-E-003", message="--inputs 必须是 文件名 -> 输入对象 的 JSON 对象",
                       fix="例如 t.json 对应一个含 template 字段的对象")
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
        schema = doc.get("schema") if isinstance(doc, dict) else None
        if schema != CLOSURE_SCHEMA and schema not in PLAN_INPUT_KEYS:
            ignored.append({"file": path.name, "reason": "not a route plan (schema=%r)" % (schema,)})
            continue
        probe: dict[str, Any] = {"previous": doc}
        if root:
            probe["root"] = root
        if providers is not None:
            probe["providers"] = providers
        if contracts is not None:
            probe["contracts"] = contracts
        if schema != CLOSURE_SCHEMA:
            required = PLAN_INPUT_KEYS[schema]
            provided = inputs.get(path.name) if isinstance(inputs, dict) else None
            if not isinstance(provided, dict):
                keys = ", ".join("%s: {...}" % k for k in required)
                ignored.append({"file": path.name, "reason": "needs inputs: pass --inputs with %s -> {%s}" % (path.name, keys)})
                continue
            missing = [k for k in required if k not in provided]
            if missing:
                errors.append({"file": path.name, "message": "inputs missing key(s): %s" % ", ".join(missing)})
                continue
            bad_type = []
            for k in required:
                if k == "orders":
                    if not isinstance(provided.get(k), list):
                        bad_type.append(k)
                elif not isinstance(provided.get(k), dict):
                    bad_type.append(k)
            if bad_type:
                errors.append({"file": path.name, "message": "inputs have wrong type: %s" % ", ".join(bad_type)})
                continue
            for k in required:
                probe[k] = provided[k]
            for flag in EXTRA_FLAGS:
                if isinstance(provided.get(flag), bool):
                    probe[flag] = provided[flag]
        env = core.call("port-plan-stale", probe)
        err = envelope_from_core(env)
        if err is not None:
            errors.append({"file": path.name, "message": str(err)})
            continue
        diff = env.get("result") or {}
        is_stale = diff.get("stale") is not False
        entry = {
            "file": path.name,
            "plan_schema": schema,
            "plan_digest": doc.get("plan_digest"),
            "reachable": doc.get("reachable") is True or doc.get("routable") is True,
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


def sweep_repeat(directory: Any, *, repeat: int = 1, interval: float = 0.0, root: str | None = None,
                 providers: Any = None, contracts: Any = None, inputs: Any = None,
                 sleep: Any = None) -> dict:
    """Run the read-only sweep several times with a bounded wait between cycles.

    repeat == 0 keeps polling in the foreground until KeyboardInterrupt (Ctrl+C);
    the partial batch report is still returned with interrupted=true.
    """
    if isinstance(repeat, bool) or not isinstance(repeat, int) or repeat < 0:
        raise AppError("NF-E-003", message="--repeat 必须是 >= 0 的整数（0 = 直到 Ctrl+C）",
                       fix="给 --repeat 2 之类的非负整数")
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or interval < 0:
        raise AppError("NF-E-003", message="--interval 必须 >= 0", fix="给 --interval 0.5 之类的非负数")
    wait = sleep if sleep is not None else time.sleep
    reports: list[dict] = []
    interrupted = False
    cycle = 0
    while True:
        cycle += 1
        reports.append(sweep(directory, root=root, providers=providers, contracts=contracts, inputs=inputs))
        if repeat > 0 and cycle >= repeat:
            break
        try:
            if interval > 0:
                wait(interval)
        except KeyboardInterrupt:
            interrupted = True
            break
    stale_seen = sorted({name for r in reports for name in r["stale"]})
    fresh_seen = sorted({name for r in reports for name in r["fresh"]})
    return {"schema": "nf-port-plan-sweep-batch/1", "directory": reports[0]["directory"],
            "repeat": repeat, "interval_seconds": interval, "cycles_completed": len(reports),
            "interrupted": interrupted, "stale_seen": stale_seen, "fresh_seen": fresh_seen,
            "reports": reports}


REFRESH_SCHEMA = "nf-port-plan-refresh/1"


def refresh(directory: Any, out_dir: Any, *, approved: bool = False, root: str | None = None,
            providers: Any = None, contracts: Any = None, inputs: Any = None) -> dict:
    """Materialize refreshed_plan files for stale entries; never overwrites existing files."""
    if approved is not True:
        raise AppError("NF-E-003", message="plan-refresh 写入需要显式 --approve",
                       fix="确认输出目录与计划内容后加 --approve")
    if not out_dir or not str(out_dir).strip():
        raise AppError("NF-E-003", message="--out 不能为空", fix="给一个输出目录")
    report = sweep(directory, root=root, providers=providers, contracts=contracts, inputs=inputs)
    stale_entries = [entry for entry in report["plans"] if entry["stale"]]
    out_base = Path(out_dir).expanduser()
    targets = [(entry, out_base / (Path(entry["file"]).stem + ".refreshed.json")) for entry in stale_entries]
    existing = [str(target) for _, target in targets if target.exists()]
    if existing:
        raise AppError("NF-E-003", message="plan-refresh 目标已存在（不覆盖）: " + ", ".join(existing),
                       fix="换一个空的输出目录")
    written: list[dict] = []
    errors: list[dict] = list(report["errors"])
    if targets:
        out_base.mkdir(parents=True, exist_ok=True)
    for entry, target in targets:
        plan = entry.get("refreshed_plan")
        if not isinstance(plan, dict):
            errors.append({"file": entry["file"], "message": "stale entry has no refreshed_plan"})
            continue
        try:
            with open(target, "x", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        except FileExistsError:
            errors.append({"file": entry["file"], "message": "target exists: " + str(target)})
            continue
        except OSError as exc:
            errors.append({"file": entry["file"], "message": "write failed: %s" % exc})
            continue
        written.append({"file": entry["file"], "out": str(target), "plan_digest": plan.get("plan_digest")})
    return {"schema": REFRESH_SCHEMA, "directory": report["directory"], "out_dir": str(out_base.resolve()),
            "stale": report["stale"], "fresh": report["fresh"], "ignored": report["ignored"],
            "written": written, "errors": errors}
