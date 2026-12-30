"""Detached background watcher over saved Port Graph route plans.

start validates the request, writes <state>/request.json and launches a detached
worker (python -m nf_app dev plan-watch run --state DIR). The worker re-sweeps the
plan directory every interval, optionally materializes refreshed_plan files into
--out (only with explicit --approve, never overwriting existing files), keeps its
own stale cache under the state directory and records progress in <state>/state.json.
stop writes <state>/stop and waits for the worker to exit; status is read-only.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from . import port_plan_sweep as sweep_mod
from .canonical import canonical_bytes
from .errors import AppError
from .io_utils import read_json

WATCH_SCHEMA = "nf-port-plan-watch/1"
START_SCHEMA = "nf-port-plan-watch-start/1"
STATUS_SCHEMA = "nf-port-plan-watch-status/1"
STOP_SCHEMA = "nf-port-plan-watch-stop/1"
REQUEST_SCHEMA = "nf-port-plan-watch-request/1"


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _write_json_atomic(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=1) + "\n"
    tmp = path.with_name(path.name + ".tmp-" + str(os.getpid()))
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    last: OSError | None = None
    for _ in range(50):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:  # Windows: a concurrent reader holds the target briefly
            last = exc
            time.sleep(0.02)
    try:
        os.unlink(tmp)
    except OSError:
        pass
    raise last if last is not None else OSError("replace failed")


def _state_path(state_dir: Any) -> Path:
    return Path(state_dir).expanduser() / "state.json"


def _read_state(state_dir: Any) -> dict | None:
    p = _state_path(state_dir)
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(doc, dict) or doc.get("schema") != WATCH_SCHEMA:
        return None
    return doc


def _pid_alive(pid: Any) -> bool:
    """Cross-platform liveness check (never sends signal 0 through os.kill on Windows)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False



def _write_refreshed_sweep(rep: dict, out_dir: Any) -> tuple[list[str], list[str], int]:
    out_base = Path(out_dir).expanduser()
    out_base.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    skipped: list[str] = []
    write_errors = 0
    for entry in rep.get("plans") or []:
        if not entry.get("stale"):
            continue
        target = out_base / (Path(entry["file"]).stem + ".refreshed.json")
        if target.exists():
            skipped.append(entry["file"])
            continue
        plan = entry.get("refreshed_plan")
        if not isinstance(plan, dict):
            write_errors += 1
            continue
        try:
            with open(target, "x", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            written.append(entry["file"])
        except OSError:
            write_errors += 1
    return written, skipped, write_errors


RUNTIME_KEYS = ("plugin_dir", "plugin_contract", "skill_command", "granted_permissions", "bundles", "reenter", "retry_failed")


def _runtime_args(runtime: dict) -> tuple[dict, int, str | None]:
    """Validate a per-plan runtime.json; return (port_plan_exec kwargs, retry_failed budget, error)."""
    if not runtime:
        return {}, 0, None
    unknown = sorted(set(runtime) - set(RUNTIME_KEYS))
    if unknown:
        return {}, 0, "runtime config has unknown key(s): %s" % ", ".join(unknown)
    out: dict = {}
    for key, dest in (("plugin_dir", "plugin_dirs"), ("plugin_contract", "plugin_contracts"),
                      ("skill_command", "skill_commands")):
        value = runtime.get(key)
        if value is None:
            continue
        if not isinstance(value, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in value.items()):
            return {}, 0, "runtime %s must be an object of step->string" % key
        out[dest] = value
    granted = runtime.get("granted_permissions")
    if granted is not None:
        if not isinstance(granted, list) or any(not isinstance(x, str) for x in granted):
            return {}, 0, "runtime granted_permissions must be an array of strings"
        out["granted_permissions"] = granted
    bundles = runtime.get("bundles")
    if bundles is not None:
        if not isinstance(bundles, str) or not bundles:
            return {}, 0, "runtime bundles must be a non-empty string"
        out["bundles"] = bundles
    reenter = runtime.get("reenter")
    if reenter is not None:
        if not isinstance(reenter, list) or any(not isinstance(x, str) or not x for x in reenter):
            return {}, 0, "runtime reenter must be an array of step ids"
        out["reenter_steps"] = reenter
    retry = runtime.get("retry_failed")
    if retry is not None:
        if isinstance(retry, bool) or not isinstance(retry, int) or retry < 0:
            return {}, 0, "runtime retry_failed must be a non-negative integer"
    return out, int(retry or 0), None


def _execute_stale_entries(rep: dict, req: dict, doc: dict, state: Path) -> dict:
    """Execute each refreshed stale plan at most once per (refreshed plan + requests + runtime config) digest."""
    from . import port_plan_exec
    from .io_utils import read_json

    keys = doc.get("execution_keys")
    if not isinstance(keys, list):
        keys = []
    keyset = {k for k in keys if isinstance(k, str)}
    executions = doc.get("executions")
    if not isinstance(executions, dict):
        executions = {}
    reqdir = Path(req["requests_dir"]) if req.get("requests_dir") else None
    allow = list(req.get("allow_buckets") or [])
    results: list[dict] = []
    for entry in rep.get("plans") or []:
        if not entry.get("stale"):
            continue
        plan = entry.get("refreshed_plan")
        if not isinstance(plan, dict):
            results.append({"file": entry["file"], "status": "skipped", "error": "missing refreshed_plan"})
            continue
        rp = reqdir / (Path(entry["file"]).stem + ".requests.json") if reqdir else None
        if rp is None or not rp.is_file():
            results.append({"file": entry["file"], "status": "skipped", "error": "requests file missing"})
            continue
        try:
            requests = read_json(rp)
            if not isinstance(requests, dict):
                raise ValueError("requests must be a JSON object")
        except Exception as exc:  # noqa: BLE001 - recorded per plan, never executed
            results.append({"file": entry["file"], "status": "skipped", "error": "requests unreadable: %s" % exc})
            continue
        runtime: dict = {}
        rt_path = reqdir / (Path(entry["file"]).stem + ".runtime.json") if reqdir else None
        if rt_path is not None and rt_path.is_file():
            try:
                loaded = read_json(rt_path)
                if not isinstance(loaded, dict):
                    raise ValueError("runtime config must be a JSON object")
                runtime = loaded
            except Exception as exc:  # noqa: BLE001 - recorded per plan, never executed
                results.append({"file": entry["file"], "status": "skipped", "error": "runtime config unreadable: %s" % exc})
                continue
        runtime_kwargs, retry_failed, runtime_error = _runtime_args(runtime)
        if runtime_error:
            results.append({"file": entry["file"], "status": "skipped", "error": runtime_error})
            continue
        key = hashlib.sha256(canonical_bytes({"plan": plan, "requests": requests, "runtime": runtime})).hexdigest()
        exec_dir = state / "executions"
        target = exec_dir / (Path(entry["file"]).stem + "." + key[:12] + ".json")
        resume_from: dict | None = None
        attempt = 1
        if key in keyset:
            prev = executions.get(key) if isinstance(executions.get(key), dict) else None
            if prev is not None and prev.get("ok") is True:
                results.append({"file": entry["file"], "status": "already", "key": key})
                continue
            attempts = int(prev.get("attempts") or 1) if isinstance(prev, dict) else 1
            if retry_failed <= 0 or attempts >= 1 + retry_failed:
                results.append({"file": entry["file"], "status": "already", "key": key})
                continue
            try:
                prev_record = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                prev_record = {}
            candidate = prev_record.get("result") if isinstance(prev_record, dict) else None
            if not isinstance(candidate, dict):
                results.append({"file": entry["file"], "status": "already", "key": key})
                continue
            resume_from = candidate
            attempt = attempts + 1
        else:
            keyset.add(key)
            keys.append(key)
        record: dict = {"schema": "nf-port-plan-watch-exec/1", "file": entry["file"],
                        "plan_digest": plan.get("plan_digest"), "key": key}
        try:
            result = port_plan_exec.execute(
                plan, requests, root=req.get("root"), providers=req.get("providers"),
                contracts=req.get("contracts"), allow_buckets=allow, approved=True,
                grant_path=os.environ.get("NF_CAPABILITY_GRANT"), resume_from=resume_from,
                **runtime_kwargs)
            ok = bool(result.get("ok"))
            record.update({"ok": ok, "result": result,
                           "error": None if ok else {"code": "plan_exec_failed", "message": "plan executed with a failed step"}})
        except Exception as exc:  # noqa: BLE001 - recorded per plan
            ok = False
            code = getattr(exc, "code", None) or type(exc).__name__
            record.update({"ok": False, "result": None, "error": {"code": str(code), "message": str(exc)}})
        exec_dir.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True, indent=1) + "\n")
        executions[key] = {"file": entry["file"], "attempts": attempt, "ok": bool(ok), "resumed": resume_from is not None}
        item = {"file": entry["file"], "status": "ok" if ok else "failed", "key": key}
        if attempt > 1:
            item["attempt"] = attempt
        results.append(item)
    doc["execution_keys"] = keys
    doc["executions"] = executions
    return {"executed": sum(1 for r in results if r["status"] in ("ok", "failed")),
            "ok": sum(1 for r in results if r["status"] == "ok"),
            "failed": sum(1 for r in results if r["status"] == "failed"),
            "already": sum(1 for r in results if r["status"] == "already"),
            "skipped": sum(1 for r in results if r["status"] == "skipped"),
            "files": results}


def start(directory: Any, state_dir: Any, *, out_dir: Any = None, approve: bool = False,
          interval: float = 1.0, cycles: int = 0, root: str | None = None,
          providers: Any = None, contracts: Any = None, inputs: Any = None,
          execute: bool = False, requests_dir: Any = None,
          allow_buckets: list[str] | tuple[str, ...] = ()) -> dict:
    if not directory or not str(directory).strip():
        raise AppError("NF-E-003", message="plan-watch 需要 --dir", fix="--dir 指向保存路由 plan JSON 的目录")
    base = Path(directory).expanduser()
    if not base.is_dir():
        raise AppError("NF-E-003", message="plan-watch 需要存在的目录: %s" % directory,
                       fix="--dir 指向保存路由 plan JSON 的目录")
    if not state_dir or not str(state_dir).strip():
        raise AppError("NF-E-003", message="plan-watch 需要 --state 目录", fix="--state 指向守护状态/日志目录")
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or interval <= 0:
        raise AppError("NF-E-003", message="--interval 必须是 > 0 的秒数", fix="例如 --interval 2")
    interval_ms = int(round(float(interval) * 1000))
    if interval_ms <= 0:
        raise AppError("NF-E-003", message="--interval 至少 0.001 秒", fix="例如 --interval 2")
    if isinstance(cycles, bool) or not isinstance(cycles, int) or cycles < 0:
        raise AppError("NF-E-003", message="--cycles 必须是 >= 0 的整数（0 = 直到 stop）", fix="给 --cycles 0 或正整数")
    if approve and not out_dir:
        raise AppError("NF-E-003", message="--approve 需要 --out 输出目录", fix="加 --out 或去掉 --approve")
    if out_dir and not approve:
        raise AppError("NF-E-003", message="--out 写入刷新计划需要 --approve", fix="加 --approve 明确同意写入刷新后的计划")
    allowed_buckets: list[str] = []
    if execute:
        from .port_plan_exec import WRITE_BUCKETS
        if not (approve and out_dir):
            raise AppError("NF-E-003", message="--execute 需要同时 --approve --out（先刷新再执行；只读计划也走显式同意）",
                           fix="加 --out OUT --approve，或去掉 --execute")
        if not requests_dir or not Path(requests_dir).expanduser().is_dir():
            raise AppError("NF-E-003", message="--execute 需要存在的 --requests-dir（<stem>.requests.json）",
                           fix="--requests-dir 指向存放每个计划请求映射 JSON 的目录")
        for bucket in allow_buckets or []:
            if bucket not in WRITE_BUCKETS:
                raise AppError("NF-E-003", message="unknown capability bucket(s): %s" % bucket,
                               fix="可写桶：%s" % ", ".join(sorted(WRITE_BUCKETS)))
            if bucket not in allowed_buckets:
                allowed_buckets.append(bucket)
    elif requests_dir or allow_buckets:
        raise AppError("NF-E-003", message="--requests-dir/--allow-bucket 只与 --execute 一起使用",
                       fix="加 --execute，或去掉这些参数")
    state = Path(state_dir).expanduser().resolve()
    existing = _read_state(state)
    if isinstance(existing, dict) and existing.get("status") in ("starting", "running") and _pid_alive(existing.get("pid")):
        raise AppError("NF-E-003", message="plan-watch 已在运行（pid=%s）" % existing.get("pid"),
                       fix="先 nf dev plan-watch stop --state ... 或换一个 --state 目录")
    state.mkdir(parents=True, exist_ok=True)
    stop_flag = state / "stop"
    try:
        stop_flag.unlink()
    except FileNotFoundError:
        pass
    request = {"schema": REQUEST_SCHEMA, "directory": str(base.resolve()),
               "out_dir": str(Path(out_dir).expanduser().resolve()) if out_dir else None,
               "refresh": bool(approve), "interval_ms": interval_ms, "cycles": cycles,
               "root": str(Path(root).expanduser().resolve()) if root else None,
               "providers": providers, "contracts": contracts, "inputs": inputs,
               "execute": bool(execute),
               "requests_dir": str(Path(requests_dir).expanduser().resolve()) if requests_dir else None,
               "allow_buckets": allowed_buckets}
    _write_json_atomic(state / "request.json", request)
    initial = {"schema": WATCH_SCHEMA, "status": "starting", "pid": None, "started_at": _now(),
               "updated_at": _now(), "directory": request["directory"], "out_dir": request["out_dir"],
               "refresh": request["refresh"], "interval_seconds": interval_ms / 1000.0,
               "cycles": cycles, "cycles_completed": 0, "last": None, "error": None,
               "execute": bool(execute), "execution_keys": []}
    _write_json_atomic(state / "state.json", initial)
    cli_dir = Path(__file__).resolve().parents[1]
    repo_root = Path(__file__).resolve().parents[3]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(cli_dir) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONUTF8"] = "1"
    cmd = [sys.executable, "-m", "nf_app", "dev", "plan-watch", "run", "--state", str(state)]
    creationflags = 0
    extra: dict[str, Any] = {}
    if os.name == "nt":
        creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        extra["start_new_session"] = True
    log_path = state / "watch.log"
    with open(log_path, "ab") as log:
        proc = subprocess.Popen(cmd, cwd=str(repo_root), env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log, close_fds=True, creationflags=creationflags, **extra)
    return {"schema": START_SCHEMA, "state_dir": str(state), "pid": proc.pid, "state": initial}


def status(state_dir: Any) -> dict:
    state = _read_state(state_dir)
    if state is None:
        raise AppError("NF-E-004", message="plan-watch 状态不存在或不是 %s: %s" % (WATCH_SCHEMA, state_dir),
                       fix="先 nf dev plan-watch start --state ...")
    alive = _pid_alive(state.get("pid")) if state.get("status") in ("starting", "running") else False
    return {"schema": STATUS_SCHEMA, "state_dir": str(Path(state_dir).expanduser().resolve()),
            "alive": bool(alive), "state": state}


def stop(state_dir: Any, *, timeout: float = 5.0) -> dict:
    state_path = _state_path(state_dir)
    state = _read_state(state_dir)
    if state is None:
        raise AppError("NF-E-004", message="plan-watch 状态不存在或不是 %s: %s" % (WATCH_SCHEMA, state_dir),
                       fix="先 nf dev plan-watch start --state ...")
    pid = state.get("pid")
    was_alive = _pid_alive(pid) if state.get("status") in ("starting", "running") else False
    stop_flag = Path(state_dir).expanduser() / "stop"
    stop_flag.parent.mkdir(parents=True, exist_ok=True)
    stop_flag.write_text("stop\n", encoding="utf-8")
    forced = False
    deadline = time.monotonic() + max(0.0, float(timeout))
    while was_alive and _pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    if was_alive and _pid_alive(pid):
        forced = True
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, text=True)
        else:
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass
            time.sleep(0.2)
            if _pid_alive(pid):
                try:
                    os.kill(int(pid), signal.SIGKILL)
                except OSError:
                    pass
    latest = _read_state(state_dir) or state
    if latest.get("status") in ("starting", "running") and not _pid_alive(latest.get("pid")):
        latest = dict(latest)
        latest["status"] = "stopped"
        latest["updated_at"] = _now()
        _write_json_atomic(state_path, latest)
    return {"schema": STOP_SCHEMA, "state_dir": str(Path(state_dir).expanduser().resolve()),
            "was_alive": bool(was_alive), "forced": forced, "state": latest}


def run_worker(state_dir: Any) -> dict:
    """Worker loop: re-sweep each interval, optionally materialize refreshed plans, update state.json."""
    state = Path(state_dir).expanduser().resolve()
    req_path = state / "request.json"
    if not req_path.is_file():
        raise AppError("NF-E-004", message="plan-watch request.json 不存在: %s" % req_path, fix="用 plan-watch start 创建")
    req = read_json(req_path)
    if not isinstance(req, dict) or req.get("schema") != REQUEST_SCHEMA:
        raise AppError("NF-E-003", message="plan-watch request.json 不是 %s" % REQUEST_SCHEMA, fix="重新 plan-watch start")
    doc = _read_state(state) or {"schema": WATCH_SCHEMA, "started_at": _now(),
                                 "directory": req.get("directory"), "out_dir": req.get("out_dir"),
                                 "refresh": bool(req.get("refresh")), "interval_seconds": req.get("interval_seconds"),
                                 "cycles": req.get("cycles"), "cycles_completed": 0, "last": None, "error": None}
    if not isinstance(doc.get("execution_keys"), list):
        doc["execution_keys"] = []
    doc["execute"] = bool(req.get("execute"))
    doc["pid"] = os.getpid()
    doc["status"] = "running"
    doc["updated_at"] = _now()
    doc["error"] = None
    _write_json_atomic(state / "state.json", doc)
    cache_path = state / "stale-cache.json"
    cache: dict = {}
    stop_flag = state / "stop"
    interval = float(req.get("interval_ms") or 1000) / 1000.0
    cycles = int(req.get("cycles") or 0)
    completed = int(doc.get("cycles_completed") or 0)
    common = {"root": req.get("root"), "providers": req.get("providers"),
              "contracts": req.get("contracts"), "inputs": req.get("inputs")}
    final_status = "stopped"
    try:
        while True:
            if stop_flag.exists():
                final_status = "stopped"
                break
            if req.get("execute"):
                rep = sweep_mod.sweep(req["directory"], cache=cache, **common)
                written, skipped, write_errors = _write_refreshed_sweep(rep, req.get("out_dir"))
                exec_summary = _execute_stale_entries(rep, req, doc, state)
                last = {"schema": rep.get("schema"), "scanned": rep.get("scanned"),
                        "evaluated": rep.get("evaluated"), "stale": len(rep.get("stale") or []),
                        "fresh": len(rep.get("fresh") or []), "written": len(written),
                        "skipped_existing": len(skipped), "write_errors": write_errors,
                        "errors": len(rep.get("errors") or []), "cache": rep.get("cache"),
                        "exec": exec_summary}
            elif req.get("refresh"):
                rep = sweep_mod.refresh(req["directory"], req["out_dir"], approved=True,
                                        skip_existing=True, cache=cache, **common)
                last = {"schema": rep.get("schema"), "stale": len(rep.get("stale") or []),
                        "fresh": len(rep.get("fresh") or []), "written": len(rep.get("written") or []),
                        "skipped_existing": len(rep.get("skipped_existing") or []),
                        "errors": len(rep.get("errors") or []), "cache": rep.get("cache")}
            else:
                rep = sweep_mod.sweep(req["directory"], cache=cache, **common)
                last = {"schema": rep.get("schema"), "scanned": rep.get("scanned"),
                        "evaluated": rep.get("evaluated"), "stale": len(rep.get("stale") or []),
                        "fresh": len(rep.get("fresh") or []), "ignored": len(rep.get("ignored") or []),
                        "errors": len(rep.get("errors") or []), "cache": rep.get("cache")}
            sweep_mod.save_cache(cache_path, cache)
            completed += 1
            doc["status"] = "running"
            doc["pid"] = os.getpid()
            doc["cycles_completed"] = completed
            doc["updated_at"] = _now()
            doc["last"] = last
            _write_json_atomic(state / "state.json", doc)
            if cycles > 0 and completed >= cycles:
                final_status = "finished"
                break
            deadline = time.monotonic() + interval
            while time.monotonic() < deadline:
                if stop_flag.exists():
                    break
                time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
    except BaseException as exc:  # noqa: BLE001 - worker must persist the failure in state.json
        doc["status"] = "failed"
        doc["error"] = "%s: %s" % (type(exc).__name__, exc)
        doc["cycles_completed"] = completed
        doc["updated_at"] = _now()
        _write_json_atomic(state / "state.json", doc)
        raise
    doc["status"] = final_status
    doc["updated_at"] = _now()
    _write_json_atomic(state / "state.json", doc)
    return doc
