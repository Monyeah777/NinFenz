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
import shlex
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
    if state.exists() and not state.is_dir():
        raise AppError("NF-E-003", message="--state 必须是目录（当前路径是文件）: %s" % state,
                       fix="换一个 --state 目录路径")
    existing = _read_state(state)
    if isinstance(existing, dict) and existing.get("status") in ("starting", "running") and _pid_alive(existing.get("pid")):
        raise AppError("NF-E-003", message="plan-watch 已在运行（pid=%s）" % existing.get("pid"),
                       fix="先 nf dev plan-watch stop --state ... 或换一个 --state 目录")
    try:
        state.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AppError("NF-E-003", message="无法创建 plan-watch 状态目录: %s" % exc, fix="检查 --state 路径与权限") from exc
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
    try:
        _write_json_atomic(state / "request.json", request)
    except OSError as exc:
        raise AppError("NF-E-003", message="无法写 plan-watch request.json: %s" % exc, fix="检查 --state 目录权限") from exc
    carry_keys = existing.get("execution_keys") if isinstance(existing, dict) and isinstance(existing.get("execution_keys"), list) else []
    carry_exec = existing.get("executions") if isinstance(existing, dict) and isinstance(existing.get("executions"), dict) else {}
    initial = {"schema": WATCH_SCHEMA, "status": "starting", "pid": None, "started_at": _now(),
               "updated_at": _now(), "directory": request["directory"], "out_dir": request["out_dir"],
               "refresh": request["refresh"], "interval_seconds": interval_ms / 1000.0,
               "cycles": cycles, "cycles_completed": 0, "last": None, "error": None,
               "execute": bool(execute), "execution_keys": carry_keys, "executions": carry_exec}
    try:
        _write_json_atomic(state / "state.json", initial)
    except OSError as exc:
        raise AppError("NF-E-003", message="无法写 plan-watch state.json: %s" % exc, fix="检查 --state 目录权限") from exc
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
    try:
        with open(log_path, "ab") as log:
            proc = subprocess.Popen(cmd, cwd=str(repo_root), env=env, stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=log, close_fds=True, creationflags=creationflags, **extra)
    except OSError as exc:
        raise AppError("NF-E-003", message="无法启动 plan-watch worker: %s" % exc,
                       fix="检查 python 可执行文件与 --state 目录权限") from exc
    return {"schema": START_SCHEMA, "state_dir": str(state), "pid": proc.pid, "state": initial}


def status(state_dir: Any) -> dict:
    state = _read_state(state_dir)
    if state is None:
        raise AppError("NF-E-004", message="plan-watch 状态不存在或不是 %s: %s" % (WATCH_SCHEMA, state_dir),
                       fix="先 nf dev plan-watch start --state ...")
    alive = _pid_alive(state.get("pid")) if state.get("status") in ("starting", "running") else False
    status_value = state.get("status")
    effective = "dead" if status_value in ("starting", "running") and not alive else status_value
    return {"schema": STATUS_SCHEMA, "state_dir": str(Path(state_dir).expanduser().resolve()),
            "alive": bool(alive), "effective_status": effective, "state": state}


def stop(state_dir: Any, *, timeout: float = 5.0) -> dict:
    state_path = _state_path(state_dir)
    state = _read_state(state_dir)
    if state is None:
        raise AppError("NF-E-004", message="plan-watch 状态不存在或不是 %s: %s" % (WATCH_SCHEMA, state_dir),
                       fix="先 nf dev plan-watch start --state ...")
    pid = state.get("pid")
    was_alive = _pid_alive(pid) if state.get("status") in ("starting", "running") else False
    stop_flag = Path(state_dir).expanduser() / "stop"
    try:
        stop_flag.parent.mkdir(parents=True, exist_ok=True)
        stop_flag.write_text("stop\n", encoding="utf-8")
    except OSError as exc:
        raise AppError("NF-E-003", message="无法写 stop 旗标: %s" % exc, fix="检查 --state 目录权限") from exc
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


def run_worker(state_dir: Any, *, once: bool = False, forever: bool = False) -> dict:
    """Worker loop: re-sweep each interval, optionally materialize refreshed plans, update state.json.

    once=True runs exactly one cycle then exits (used by OS scheduled task triggers); it clears any
    stale stop flag first and preserves execution_keys/executions recorded in state.json.
    """
    if once and forever:
        raise AppError("NF-E-003", message="--once 与 --forever 不能同时使用", fix="二选一")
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
    if cache_path.is_file():
        try:
            cache = sweep_mod.load_cache(cache_path)
        except AppError:
            cache = {}
    stop_flag = state / "stop"
    if once or forever:
        try:
            stop_flag.unlink()
        except FileNotFoundError:
            pass
    interval = float(req.get("interval_ms") or 1000) / 1000.0
    cycles = 1 if once else (0 if forever else int(req.get("cycles") or 0))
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


TASK_SCHEMA = "nf-port-plan-watch-task/1"


def _check_task_name(name: Any) -> str:
    if not isinstance(name, str) or not (1 <= len(name) <= 80):
        raise AppError("NF-E-003", message="task name must be 1..80 characters", fix="例如 NFPortWatch-<id>")
    ok = all(ch.isalnum() or ch in "_.-" for ch in name) and name[0].isalnum()
    if not ok:
        raise AppError("NF-E-003", message="task name may only use letters, digits, _ . - (must start alphanumeric)", fix="换一个简单任务名")
    return name


def task_descriptor(state_dir: Any, *, every: int = 10, unit: str = "minute", name: Any = None,
                    python_exe: Any = None, cli_dir: Any = None, repo_root: Any = None,
                    platform: str | None = None, startup_dir: Any = None) -> dict:
    """Build an OS scheduled task descriptor that runs one plan-watch cycle per trigger."""
    state = Path(state_dir).expanduser().resolve()
    req_path = state / "request.json"
    if not req_path.is_file():
        raise AppError("NF-E-004", message="plan-watch request.json 不存在: %s" % req_path,
                       fix="先用 plan-watch start 创建请求，再生成周期任务")
    req = read_json(req_path)
    if not isinstance(req, dict) or req.get("schema") != REQUEST_SCHEMA:
        raise AppError("NF-E-003", message="plan-watch request.json 不是 %s" % REQUEST_SCHEMA, fix="重新 plan-watch start")
    if isinstance(every, bool) or not isinstance(every, int) or every < 1:
        raise AppError("NF-E-003", message="--every 必须是 >= 1 的整数", fix="例如 --every 10 --unit minute")
    platform = platform or ("windows" if os.name == "nt" else "posix")
    if platform not in ("windows", "posix"):
        raise AppError("NF-E-003", message="platform must be windows or posix", fix="留空按当前平台，或传 windows/posix")
    allowed_units = ("minute", "hour", "logon", "startup") if platform == "windows" else ("minute", "hour", "boot")
    if unit not in allowed_units:
        raise AppError("NF-E-003", message="--unit for %s must be one of %s" % (platform, ", ".join(allowed_units)),
                       fix="Windows 用 minute/hour/logon；POSIX 用 minute/hour/boot")
    if name is None:
        name = "NFPortWatch-" + hashlib.sha256(str(state).encode("utf-8")).hexdigest()[:12]
    name = _check_task_name(name)
    py = str(python_exe or sys.executable)
    cli = str(Path(cli_dir).resolve()) if cli_dir else str(Path(__file__).resolve().parents[1])
    repo = str(Path(repo_root).resolve()) if repo_root else str(Path(__file__).resolve().parents[3])
    periodic = unit in ("minute", "hour")
    argv = [py, "-m", "nf_app", "dev", "plan-watch", "run", "--state", str(state),
            "--once" if periodic else "--forever", "--json"]
    if platform == "windows":
        cmdline = subprocess.list2cmdline(argv)
        launcher_path = state / "run-watch.cmd"
        launcher = ["@echo off", "chcp 65001 >nul", "setlocal", 'set "PYTHONPATH=%s"' % cli,
                    'cd /d "%s"' % repo, 'set "PYTHONUTF8=1"', cmdline, "exit /b %ERRORLEVEL%"]
        tr = subprocess.list2cmdline(["cmd.exe", "/c", str(launcher_path)])
        if unit == "logon":
            register = {"tool": "schtasks", "argv": ["schtasks", "/Create", "/SC", "ONLOGON", "/TN", name, "/TR", tr, "/F"]}
            schedule = {"kind": "schtasks", "sc": "ONLOGON"}
        elif unit == "startup":
            if startup_dir:
                folder = Path(startup_dir).expanduser()
            else:
                appdata = os.environ.get("APPDATA")
                if not appdata:
                    raise AppError("NF-E-003", message="--unit startup 需要 APPDATA 或显式 startup_dir", fix="在 Windows 用户会话运行，或传 startup_dir")
                folder = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
            target = folder / (name + ".cmd")
            content = "@echo off\r\nstart \"\" /min \"" + str(launcher_path) + "\"\r\n"
            register = {"tool": "startup-folder", "path": str(target), "content": content}
            schedule = {"kind": "startup-folder", "path": str(target)}
        else:
            sc = "MINUTE" if unit == "minute" else "HOURLY"
            register = {"tool": "schtasks", "argv": ["schtasks", "/Create", "/SC", sc, "/MO", str(every), "/TN", name, "/TR", tr, "/F"]}
            schedule = {"kind": "schtasks", "sc": sc, "mo": every}
    else:
        if unit == "minute" and every > 59:
            raise AppError("NF-E-003", message="--every 在 minute 单位下需 1..59", fix="减小 --every 或改用 --unit hour")
        if unit == "hour" and every > 23:
            raise AppError("NF-E-003", message="--every 在 hour 单位下需 1..23", fix="减小 --every")
        launcher_path = state / "run-watch.sh"
        run_line = "exec " + " ".join(shlex.quote(x) for x in argv)
        launcher = ["#!/bin/sh", "export PYTHONPATH=%s" % shlex.quote(cli), "cd %s" % shlex.quote(repo),
                    "export PYTHONUTF8=1", run_line]
        if unit == "boot":
            cron_expr = "@reboot"
        elif unit == "minute":
            cron_expr = ("*/%d * * * *" % every) if every > 1 else "* * * * *"
        else:
            cron_expr = ("0 */%d * * *" % every) if every > 1 else "0 * * * *"
        cron_line = "%s cd %s && PYTHONPATH=%s PYTHONUTF8=1 %s" % (
            cron_expr, shlex.quote(repo), shlex.quote(cli), " ".join(shlex.quote(x) for x in argv))
        marker = "# nf-port-watch:%s" % name
        register = {"tool": "crontab", "argv": ["crontab", "-l"], "install_argv": ["crontab", "-"],
                    "line": cron_line, "marker": marker}
        schedule = {"kind": "cron", "expression": cron_expr}
    descriptor = {"schema": TASK_SCHEMA, "platform": platform, "name": name, "state_dir": str(state),
                  "every": every if periodic else None, "unit": unit, "command": argv, "cwd": repo,
                  "env": {"PYTHONPATH": cli, "PYTHONUTF8": "1"}, "schedule": schedule,
                  "launcher": {"path": str(launcher_path), "content": "\n".join(launcher) + "\n"},
                  "register": register, "written": False, "registered": False}
    return descriptor


def write_launcher(descriptor: dict) -> dict:
    if not isinstance(descriptor, dict) or descriptor.get("schema") != TASK_SCHEMA:
        raise AppError("NF-E-003", message="plan-watch task descriptor must be %s" % TASK_SCHEMA)
    path = Path(descriptor["launcher"]["path"])
    newline = "\r\n" if descriptor.get("platform") == "windows" else "\n"
    text = descriptor["launcher"]["content"].replace("\r\n", "\n").replace("\n", newline)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    except OSError as exc:
        raise AppError("NF-E-003", message="无法写启动脚本: %s" % exc,
                       fix="检查 --state 目录权限或同名目录占用") from exc
    if descriptor.get("platform") != "windows":
        try:
            os.chmod(path, 0o755)
        except OSError:
            pass
    out = dict(descriptor)
    out["written"] = True
    return out


def save_task_descriptor(state_dir: Any, descriptor: dict) -> dict:
    state = Path(state_dir).expanduser().resolve()
    try:
        _write_json_atomic(state / "task.json", descriptor)
    except OSError as exc:
        raise AppError("NF-E-003", message="无法写 task.json: %s" % exc, fix="检查 --state 目录权限") from exc
    return {"path": str(state / "task.json")}


def apply_task(descriptor: dict, *, runner: Any = None) -> dict:
    """Register the descriptor through schtasks (Windows) or crontab (POSIX). runner is injectable for tests."""
    if not isinstance(descriptor, dict) or descriptor.get("schema") != TASK_SCHEMA:
        raise AppError("NF-E-003", message="plan-watch task descriptor must be %s" % TASK_SCHEMA)
    run = runner or subprocess.run
    reg = descriptor.get("register") or {}
    if descriptor.get("platform") == "windows":
        launcher = Path((descriptor.get("launcher") or {}).get("path") or "")
        if not str(launcher) or not launcher.is_file():
            raise AppError("NF-E-003", message="launcher script missing; write it before --apply",
                           fix="先运行 plan-watch task --write 生成启动脚本，再 --apply")
        if reg.get("tool") == "startup-folder":
            target = Path(reg.get("path") or "")
            if not str(target):
                raise AppError("NF-E-003", message="startup descriptor has no target path")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "w", encoding="utf-8", newline="") as fh:
                    fh.write(reg.get("content") or "")
            except OSError as exc:
                raise AppError("NF-E-003", message="无法写 Startup 启动脚本: %s" % exc,
                               fix="检查 Startup 目录权限: %s" % target.parent) from exc
            out = dict(descriptor)
            out["registered"] = True
            return out
        argv = list(reg.get("argv") or [])
        if not argv:
            raise AppError("NF-E-003", message="task descriptor has no schtasks argv")
        try:
            proc = run(argv, capture_output=True, text=True, timeout=60)
        except Exception as exc:  # noqa: BLE001 - registration failure is reported, not hidden
            raise AppError("NF-E-003", message="schtasks 调用失败: %s" % exc,
                           fix="在具备任务计划权限的交互会话重试，或手动执行 descriptor.register.argv") from exc
        if getattr(proc, "returncode", 1) != 0:
            detail = (getattr(proc, "stderr", "") or getattr(proc, "stdout", "") or "")[:300]
            raise AppError("NF-E-003", message="schtasks 注册失败(exit=%s): %s" % (getattr(proc, "returncode", "?"), detail),
                           fix="检查任务名/权限，或手动执行 descriptor.register.argv")
    else:
        marker = reg.get("marker") or "# nf-port-watch"
        line = reg.get("line") or ""
        try:
            cur = run(list(reg.get("argv") or ["crontab", "-l"]), capture_output=True, text=True, timeout=60)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-E-003", message="crontab -l 调用失败: %s" % exc) from exc
        stderr = (getattr(cur, "stderr", "") or "").lower()
        if getattr(cur, "returncode", 1) != 0 and "no crontab" not in stderr:
            raise AppError("NF-E-003", message="crontab -l 失败: %s" % (getattr(cur, "stderr", "") or "")[:200])
        kept = [l for l in (getattr(cur, "stdout", "") or "").splitlines() if l not in (marker, line)]
        new_text = "\n".join(kept + [marker, line]) + "\n"
        try:
            proc = run(list(reg.get("install_argv") or ["crontab", "-"]), input=new_text,
                       capture_output=True, text=True, timeout=60)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-E-003", message="crontab 安装失败: %s" % exc) from exc
        if getattr(proc, "returncode", 1) != 0:
            raise AppError("NF-E-003", message="crontab 安装失败: %s" % (getattr(proc, "stderr", "") or "")[:200])
    out = dict(descriptor)
    out["registered"] = True
    return out


def load_task_descriptor(state_dir: Any) -> dict:
    """Load the descriptor saved by task --write/--apply from <state>/task.json."""
    state = Path(state_dir).expanduser().resolve()
    path = state / "task.json"
    if not path.is_file():
        raise AppError("NF-E-004", message="plan-watch task.json 不存在: %s" % path,
                       fix="先运行 plan-watch task --write（或 --apply）生成描述符")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise AppError("NF-E-003", message="task.json 不可读或非 JSON: %s" % exc) from exc
    if not isinstance(doc, dict) or doc.get("schema") != TASK_SCHEMA:
        raise AppError("NF-E-003", message="task.json 不是 %s" % TASK_SCHEMA, fix="重新运行 plan-watch task --write")
    return doc


def remove_task(descriptor: dict, *, runner: Any = None) -> dict:
    """Unregister the OS task described by descriptor (schtasks /Delete or crontab marker removal)."""
    if not isinstance(descriptor, dict) or descriptor.get("schema") != TASK_SCHEMA:
        raise AppError("NF-E-003", message="plan-watch task descriptor must be %s" % TASK_SCHEMA)
    run = runner or subprocess.run
    reg = descriptor.get("register") or {}
    already = False
    if descriptor.get("platform") == "windows":
        name = descriptor.get("name")
        if not isinstance(name, str) or not name:
            raise AppError("NF-E-003", message="task descriptor has no task name")
        if reg.get("tool") == "startup-folder":
            target = Path(reg.get("path") or "")
            if not str(target):
                raise AppError("NF-E-003", message="startup descriptor has no target path")
            try:
                target.unlink()
            except FileNotFoundError:
                already = True
            except OSError as exc:
                raise AppError("NF-E-003", message="无法删除 Startup 启动脚本: %s" % exc) from exc
        else:
            argv = ["schtasks", "/Delete", "/TN", name, "/F"]
            try:
                proc = run(argv, capture_output=True, text=True, timeout=60)
            except Exception as exc:  # noqa: BLE001
                raise AppError("NF-E-003", message="schtasks 删除调用失败: %s" % exc) from exc
            if getattr(proc, "returncode", 1) != 0:
                detail = (getattr(proc, "stderr", "") or getattr(proc, "stdout", "") or "")
                low = detail.lower()
                if "cannot find" in low or "does not exist" in low or "找不到" in detail or "不存在" in detail:
                    already = True
                else:
                    raise AppError("NF-E-003", message="schtasks 删除失败(exit=%s): %s" % (getattr(proc, "returncode", "?"), detail[:300]),
                                   fix="检查任务名/权限，或手动执行 schtasks /Delete /TN %s /F" % name)
    else:
        marker = reg.get("marker") or "# nf-port-watch"
        line = reg.get("line") or ""
        try:
            cur = run(list(reg.get("argv") or ["crontab", "-l"]), capture_output=True, text=True, timeout=60)
        except Exception as exc:  # noqa: BLE001
            raise AppError("NF-E-003", message="crontab -l 调用失败: %s" % exc) from exc
        stderr = (getattr(cur, "stderr", "") or "").lower()
        if getattr(cur, "returncode", 1) != 0 and "no crontab" not in stderr:
            raise AppError("NF-E-003", message="crontab -l 失败: %s" % (getattr(cur, "stderr", "") or "")[:200])
        lines = (getattr(cur, "stdout", "") or "").splitlines()
        kept = [l for l in lines if l not in (marker, line)]
        if len(kept) == len(lines):
            already = True
        else:
            new_text = ("\n".join(kept) + "\n") if kept else ""
            try:
                proc = run(list(reg.get("install_argv") or ["crontab", "-"]), input=new_text,
                           capture_output=True, text=True, timeout=60)
            except Exception as exc:  # noqa: BLE001
                raise AppError("NF-E-003", message="crontab 写回失败: %s" % exc) from exc
            if getattr(proc, "returncode", 1) != 0:
                raise AppError("NF-E-003", message="crontab 写回失败: %s" % (getattr(proc, "stderr", "") or "")[:200])
    out = dict(descriptor)
    out["registered"] = False
    out["removed"] = True
    out["already_absent"] = bool(already)
    return out

