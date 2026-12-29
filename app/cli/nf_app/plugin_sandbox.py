"""真插件代码执行沙箱（nf-plugin-sandbox/1，独立模块；不接 cli.py 注册表 / MCP / capability-registry）。

把用户提供的插件目录（manifest.json + entry .py 的 run(request)）复制到一次性临时
workspace，在独立子进程里真实执行：`python -I -S -B -X utf8 runtime/bootstrap.py`
（隔离模式：忽略 PYTHON* 环境变量、脚本目录/用户 site-packages 不进 sys.path；不导入 site；
不写字节码；最小 allowlist 环境；空 cwd=临时 workspace；stdin=DEVNULL）。

边界（best-effort，**同用户同进程内 Python 审计钩子，不是内核级/OS 级沙箱**）：
- 子进程装 sys.addaudithook（见 plugin_runtime.py）：拒绝 socket/http/urllib 网络、
  subprocess/os.system/os.exec/os.spawn、ctypes/_winapi/winreg 等原生逃生口、读 workspace 与
  Python 标准库之外的任何路径（含宿主仓库/用户敏感路径）、写 output/ 之外任何路径、改环境变量、
  chdir 出 workspace、符号链接/硬链接；插件捕获异常吞掉拒绝也会被父进程按 denied 收口。
- 插件目录只读副本 + 逐文件 sha256 复核（复制期间变化/含链接拒执行）；请求以 canonical JSON
  写进 input/request.json；插件只能写 output/（写入后由宿主按 caps 审计/收集）。
- 父进程：有界管道读取线程（stdout/stderr 超 max_*_bytes 立即 taskkill /T /F 进程树并判
  stdout_limit/stderr_limit）、超时杀进程树（timeout）、结果信封大小与 canonical result_digest
  复核、output 目录字节/文件数上限、collect_to 显式收集。
- 默认 consent 未显式同意（consent=True）直接拒绝：不读插件目录、不建 workspace、不起子进程。
- 审计：<root>/plugin-sandbox/audit.jsonl 追加链式记录（seq/prev_digest/entry_digest、
  plugin_sha/input_digest/result_digest/status/run_digest）；追加前校验整条链，损坏 fail-closed。
- 每次运行返回 nf-plugin-sandbox-run/1 记录（canonical JSON + record_digest），可供 verify_record。

威胁边界（诚实说明）：审计钩子不是内核隔离，挡不住 os._exit（父进程按 crashed 收口）、
挡不住同用户进程内未审计的 C 扩展/解释器私有接口逃逸；不提供 OS 权限/容器/虚拟机级隔离。
如需对抗恶意本机代码，应改用容器/低权限账户/Job Object 等 OS 级方案。

独立入口（未接入 nf 子命令注册表）：
    PYTHONPATH=app/cli python -m nf_app.plugin_sandbox run --plugin DIR --request JSON|@FILE|- \
        [--consent] [--root DIR] [--out DIR] [--bundle-manifest FILE --contract ID | --route-plan FILE] [--reenter-asset] [--timeout-ms N] [--json]
    PYTHONPATH=app/cli python -m nf_app.plugin_sandbox verify-audit [--root DIR] [--json]
    PYTHONPATH=app/cli python -m nf_app.plugin_sandbox verify-record --record FILE [--json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .canonical import CanonicalError, canonical_bytes, digest, sha256_hex
from .plugin_port_provider import contract_gate

ENGINE = "nf-plugin-sandbox/1"
MANIFEST_SCHEMA = "nf-plugin-sandbox-manifest/1"
RUN_SCHEMA = "nf-plugin-sandbox-run/1"
AUDIT_SCHEMA = "nf-plugin-sandbox-audit/1"
AUDIT_VERIFY_SCHEMA = "nf-plugin-sandbox-audit-verify/1"
RECORD_VERIFY_SCHEMA = "nf-plugin-sandbox-record-verify/1"
CHILD_PROTOCOL = "nf-plugin-sandbox-child/1"
ISOLATION = "isolated-python-subprocess+sys.addaudithook+bounded-io"
AUDIT_DIR = "plugin-sandbox"
AUDIT_FILE = "audit.jsonl"
GENESIS = "0" * 64
BOM = bytes([0xEF, 0xBB, 0xBF])

DEFAULT_TIMEOUT_MS = 5000
DEFAULT_MAX_STDOUT_BYTES = 65536
DEFAULT_MAX_STDERR_BYTES = 65536
DEFAULT_MAX_OUTPUT_BYTES = 1048576
DEFAULT_MAX_RESULT_BYTES = 1048576
MAX_TIMEOUT_MS = 300000
MAX_PIPE_BYTES = 16 * 1024 * 1024
MAX_OUTPUT_BYTES_LIMIT = 64 * 1024 * 1024
MAX_RESULT_BYTES_LIMIT = 8 * 1024 * 1024
MAX_OUTPUT_FILES = 256
MAX_PLUGIN_BYTES = 8 * 1024 * 1024
MAX_PLUGIN_FILES = 512
MAX_MANIFEST_BYTES = 65536
MAX_ENVELOPE_OVERHEAD = 65536
MAX_ERROR_CHARS = 2000
MAX_AUDIT_EVENTS = 200
PREVIEW_BYTES = 1024
PREVIEW_CHARS = 512

_ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")
_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
_ENTRY_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*\.py$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_RESERVED_DEVICE = {"con", "prn", "aux", "nul",
                    *("com%d" % i for i in range(1, 10)), *("lpt%d" % i for i in range(1, 10))}
_MANIFEST_KEYS = ("schema", "id", "name", "version", "description", "entry")
_MANIFEST_REQUIRED = ("schema", "id", "version", "entry")


class SandboxError(Exception):
    """宿主侧沙箱失败（参数非法 / 审计日志损坏 / IO 失败）。"""


# --------------------------------------------------------------------------- 小工具
def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _sanitize(value: Any, limit: int = MAX_ERROR_CHARS) -> str:
    text = str(value)
    return text.encode("utf-8", "replace").decode("utf-8")[:limit]


def _reject_constant(text: str):
    raise ValueError("禁止 NaN/Infinity: %s" % text)


def _no_duplicate_pairs(pairs: list):
    seen: set = set()
    for key, _ in pairs:
        if key in seen:
            raise ValueError("重复键: %s" % key)
        seen.add(key)
    return dict(pairs)


def _parse_json_strict(text: str) -> Any:
    return json.loads(text, object_pairs_hook=_no_duplicate_pairs, parse_constant=_reject_constant)


def _canonical_line(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _now_ms_since(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _within(path: str, root_real: str) -> bool:
    try:
        real = os.path.normcase(os.path.realpath(path))
    except (OSError, ValueError):
        return False
    root = os.path.normcase(root_real)
    return real == root or real.startswith(root + os.sep)


def _read_bounded(path: Path, limit: int) -> bytes | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > limit:
            return None
        return path.read_bytes()
    except OSError:
        return None


def _empty_stream() -> dict:
    return {"bytes": 0, "truncated": False, "preview": ""}


def _empty_limits() -> dict:
    return {"timeout_ms": DEFAULT_TIMEOUT_MS, "max_stdout_bytes": DEFAULT_MAX_STDOUT_BYTES,
            "max_stderr_bytes": DEFAULT_MAX_STDERR_BYTES, "max_output_bytes": DEFAULT_MAX_OUTPUT_BYTES,
            "max_result_bytes": DEFAULT_MAX_RESULT_BYTES, "max_output_files": MAX_OUTPUT_FILES}


def _validate_limits(timeout_ms: Any, max_stdout_bytes: Any, max_stderr_bytes: Any,
                     max_output_bytes: Any, max_result_bytes: Any) -> dict:
    spec = (("timeout_ms", timeout_ms, 1, MAX_TIMEOUT_MS),
            ("max_stdout_bytes", max_stdout_bytes, 1, MAX_PIPE_BYTES),
            ("max_stderr_bytes", max_stderr_bytes, 1, MAX_PIPE_BYTES),
            ("max_output_bytes", max_output_bytes, 1, MAX_OUTPUT_BYTES_LIMIT),
            ("max_result_bytes", max_result_bytes, 1, MAX_RESULT_BYTES_LIMIT))
    out = {}
    for name, value, low, high in spec:
        if not _is_int(value) or not (low <= value <= high):
            raise SandboxError("%s 必须是 %d..%d 的整数（实际 %r）" % (name, low, high, value))
        out[name] = value
    out["max_output_files"] = MAX_OUTPUT_FILES
    return out


# --------------------------------------------------------------------------- manifest / 插件树
def _manifest_issues(doc: Any) -> list[str]:
    if not isinstance(doc, dict):
        return ["manifest 必须是 JSON 对象"]
    issues: list[str] = []
    extra = sorted(set(doc) - set(_MANIFEST_KEYS))
    if extra:
        issues.append("manifest 含未知字段（closed）: %s" % ", ".join(extra))
    for key in _MANIFEST_REQUIRED:
        if key not in doc:
            issues.append("manifest 缺字段: %s" % key)
    if issues:
        return issues
    if doc.get("schema") != MANIFEST_SCHEMA:
        issues.append("schema 必须是 %s" % MANIFEST_SCHEMA)
    pid = doc.get("id")
    if not isinstance(pid, str) or not _ID_RE.match(pid) or len(pid) > 64 or pid.lower() in _RESERVED_DEVICE:
        issues.append("id 非法（要求 ^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$，<=64，非保留设备名）: %r" % (pid,))
    ver = doc.get("version")
    if not isinstance(ver, str) or not _VERSION_RE.match(ver) or len(ver) > 64:
        issues.append("version 必须是 SemVer（x.y.z[-pre][+build]）: %r" % (ver,))
    for key in ("name", "description"):
        if key in doc:
            val = doc[key]
            if not isinstance(val, str) or len(val) > 200 or _CTRL_RE.search(val):
                issues.append("%s 必须是 <=200 字符且无控制字符的字符串" % key)
    entry = doc.get("entry")
    if not isinstance(entry, str) or len(entry) > 200:
        issues.append("entry 必须是 <=200 字符的字符串")
    elif "\\" in entry or entry.startswith("/") or ":" in entry or not _ENTRY_RE.match(entry):
        issues.append("entry 必须是插件目录内的 POSIX 相对 .py 路径（禁绝对/盘符/反斜杠/..）: %r" % (entry,))
    else:
        parts = entry.split("/")
        if any(part in ("", ".", "..") for part in parts) or any(_CTRL_RE.search(part) for part in parts):
            issues.append("entry 含空段/./.. 或控制字符: %r" % (entry,))
    return issues


def _read_manifest(plugin_dir: Path) -> tuple[Any, list[str]]:
    path = plugin_dir / "manifest.json"
    if path.is_symlink():
        return None, ["manifest.json 不得是符号链接"]
    if not path.exists():
        return None, ["缺少 manifest.json"]
    if not path.is_file():
        return None, ["manifest.json 不是普通文件"]
    try:
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            return None, ["manifest.json 超过 %d 字节" % MAX_MANIFEST_BYTES]
        raw = path.read_bytes()
    except OSError as exc:
        return None, ["读取 manifest.json 失败: %s" % exc]
    if raw.startswith(BOM):
        return None, ["manifest.json 不得带 UTF-8 BOM"]
    try:
        return _parse_json_strict(raw.decode("utf-8")), []
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        return None, ["manifest.json 不是合法 JSON: %s" % exc]


def _hash_tree(root: Path) -> tuple[list[dict], list[str]]:
    """遍历目录（不跟符号链接），返回 [{path,bytes,sha256}] 与问题列表。"""
    issues: list[str] = []
    files: list[dict] = []
    root_real = os.path.realpath(str(root))
    total = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in list(dirnames):
            full = os.path.join(dirpath, name)
            if os.path.islink(full) or not _within(full, root_real):
                rel = Path(os.path.relpath(full, root)).as_posix()
                issues.append("插件目录含符号链接/越界链接: %s" % rel)
                dirnames.remove(name)
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = Path(os.path.relpath(full, root)).as_posix()
            if os.path.islink(full) or not _within(full, root_real):
                issues.append("插件目录不得含符号链接: %s" % rel)
                continue
            try:
                st = os.lstat(full)
                if not stat.S_ISREG(st.st_mode):
                    issues.append("插件目录只能含普通文件: %s" % rel)
                    continue
                total += st.st_size
                if len(files) >= MAX_PLUGIN_FILES:
                    issues.append("插件目录文件数超过 %d" % MAX_PLUGIN_FILES)
                    return files, issues
                if total > MAX_PLUGIN_BYTES:
                    issues.append("插件目录总大小超过 %d 字节" % MAX_PLUGIN_BYTES)
                    return files, issues
                data = Path(full).read_bytes()
            except OSError as exc:
                issues.append("读取插件文件失败 %s: %s" % (rel, exc))
                continue
            files.append({"path": rel, "bytes": len(data), "sha256": sha256_hex(data)})
    files.sort(key=lambda item: item["path"])
    return files, issues


def _plugin_sha256(files: list[dict]) -> str:
    joined = "".join("%s\t%s\n" % (item["path"], item["sha256"]) for item in files)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def _preflight(plugin_dir: Path) -> tuple[dict | None, dict | None, list[str]]:
    if not plugin_dir.exists() or not plugin_dir.is_dir():
        return None, None, ["插件目录不存在或不是目录"]
    doc, issues = _read_manifest(plugin_dir)
    if issues:
        return None, None, issues
    issues = _manifest_issues(doc)
    if issues:
        return None, None, issues
    files, tree_issues = _hash_tree(plugin_dir)
    if tree_issues:
        return None, None, tree_issues[:8]
    paths = {item["path"]: item for item in files}
    entry = doc["entry"]
    if entry not in paths:
        return None, None, ["entry 不在插件目录普通文件内: %s" % entry]
    meta = {"id": doc["id"], "version": doc["version"], "entry": entry,
            "entry_sha256": paths[entry]["sha256"], "plugin_sha256": _plugin_sha256(files),
            "file_count": len(files), "bytes": sum(item["bytes"] for item in files)}
    return doc, {"meta": meta, "files": files}, []


def _copy_plugin(src: Path, dst: Path, files: list[dict]) -> tuple[bool, str]:
    for item in files:
        parts = item["path"].split("/")
        target = dst.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(src.joinpath(*parts).read_bytes())
    copied, issues = _hash_tree(dst)
    expected = [(item["path"], item["bytes"], item["sha256"]) for item in files]
    actual = [(item["path"], item["bytes"], item["sha256"]) for item in copied]
    if issues or expected != actual:
        return False, "插件目录在复制期间发生变化或含链接（拒绝执行）"
    return True, ""


# --------------------------------------------------------------------------- 记录 / 审计
def _record(*, run_id: str, at: str, status: str, plugin: dict | None, input_digest: str | None,
            limits: dict, result: Any = None, result_digest: str | None = None, error: dict | None = None,
            audit_events: list | None = None, denied_total: int = 0, outputs: list | None = None,
            collected: list | None = None, stdout: dict | None = None, stderr: dict | None = None,
            duration_ms: int = 0, child_pid: int | None = None, spawned: bool = False,
            consent: bool = False, runtime_sha256: str | None = None) -> dict:
    return {
        "schema": RUN_SCHEMA,
        "run_id": run_id,
        "at": at,
        "status": status,
        "ok": status == "ok",
        "plugin": plugin,
        "input_digest": input_digest,
        "result": result,
        "result_digest": result_digest,
        "error": error,
        "audit_events": list(audit_events or []),
        "denied_total": int(denied_total),
        "outputs": list(outputs or []),
        "collected": list(collected or []),
        "stdout": stdout or _empty_stream(),
        "stderr": stderr or _empty_stream(),
        "duration_ms": int(duration_ms),
        "limits": dict(limits),
        "sandbox": {
            "engine": ENGINE,
            "isolation": ISOLATION,
            "kernel_isolation": False,
            "child_protocol": CHILD_PROTOCOL,
            "child_pid": child_pid,
            "spawned": bool(spawned),
            "consent": bool(consent),
            "runtime_sha256": runtime_sha256,
        },
    }


def _audit_path(root: Any) -> Path:
    base = Path(root).expanduser().resolve() if root is not None else Path.cwd().resolve()
    return base / AUDIT_DIR / AUDIT_FILE


def _verify_audit_file(path: Path) -> dict:
    if not path.exists():
        return {"ok": True, "exists": False, "count": 0, "issues": [], "tail_digest": GENESIS}
    issues: list[str] = []
    prev = GENESIS
    count = 0
    try:
        if path.is_symlink() or not path.is_file():
            return {"ok": False, "exists": True, "count": 0, "issues": ["审计日志不是普通文件"], "tail_digest": GENESIS}
        raw = path.read_bytes()
    except OSError as exc:
        return {"ok": False, "exists": True, "count": 0, "issues": ["读取审计日志失败: %s" % exc], "tail_digest": GENESIS}
    if raw and not raw.endswith(b"\n"):
        issues.append("最后一行缺少换行")
    lines = raw.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    for idx, line in enumerate(lines):
        try:
            text = line.decode("utf-8")
            rec = _parse_json_strict(text)
            if not isinstance(rec, dict):
                raise ValueError("非对象")
            if _canonical_line(rec).encode("utf-8") != line:
                issues.append("第%d行不是 canonical 字节" % (idx + 1))
            if rec.get("schema") != AUDIT_SCHEMA:
                issues.append("第%d行 schema 非 %s" % (idx + 1, AUDIT_SCHEMA))
            if rec.get("seq") != idx + 1:
                issues.append("第%d行 seq 不连续（实际 %r）" % (idx + 1, rec.get("seq")))
            if rec.get("prev_digest") != prev:
                issues.append("第%d行 prev_digest 与上一条 entry_digest 不符（链断）" % (idx + 1))
            body = {k: v for k, v in rec.items() if k != "entry_digest"}
            if digest(body) != rec.get("entry_digest"):
                issues.append("第%d行 entry_digest 复算不符" % (idx + 1))
            nxt = rec.get("entry_digest")
            if isinstance(nxt, str) and len(nxt) == 64 and all(c in "0123456789abcdef" for c in nxt):
                prev = nxt
            count = idx + 1
        except (ValueError, UnicodeDecodeError, RecursionError, CanonicalError) as exc:
            issues.append("第%d行不可解析: %s" % (idx + 1, exc))
            break
    return {"ok": not issues, "exists": True, "count": count, "issues": issues[:50], "tail_digest": prev}


def verify_audit_log(root: Any = None) -> dict:
    """只读校验 <root>/plugin-sandbox/audit.jsonl 的 canonical 字节、seq、prev 链与 entry_digest。"""
    path = _audit_path(root)
    info = _verify_audit_file(path)
    return {"schema": AUDIT_VERIFY_SCHEMA, "ok": info["ok"], "exists": info["exists"], "count": info["count"],
            "issues": info["issues"], "tail_digest": info["tail_digest"], "log": "plugin-sandbox/audit.jsonl"}


def _append_audit(root: Any, record: dict) -> dict:
    path = _audit_path(root)
    info = _verify_audit_file(path)
    if not info["ok"]:
        raise SandboxError("审计日志校验失败，拒绝追加: " + "; ".join(info["issues"][:3]))
    plugin = record.get("plugin") or {}
    error = record.get("error") or {}
    line = {
        "schema": AUDIT_SCHEMA,
        "seq": info["count"] + 1,
        "prev_digest": info["tail_digest"],
        "at": record["at"],
        "run_id": record["run_id"],
        "plugin_id": plugin.get("id"),
        "plugin_sha": plugin.get("plugin_sha256"),
        "input_digest": record["input_digest"],
        "result_digest": record["result_digest"],
        "status": record["status"],
        "ok": record["ok"],
        "duration_ms": record["duration_ms"],
        "error_code": error.get("code") if isinstance(error, dict) else None,
        "consent": record["sandbox"]["consent"],
        "denied_total": record["denied_total"],
        "run_digest": record["record_digest"],
    }
    line["entry_digest"] = digest(line)
    data = canonical_bytes(line) + b"\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
        fd = os.open(str(path), flags, 0o600)
        try:
            view = memoryview(data)
            while view:
                written = os.write(fd, bytes(view))
                if written <= 0:
                    raise OSError("审计日志写入 0 字节")
                view = view[written:]
        finally:
            os.close(fd)
    except OSError as exc:
        raise SandboxError("写审计日志失败: %s" % exc) from exc
    return line


def _seal_and_audit(record: dict, root: Any) -> dict:
    record["record_digest"] = digest(record)
    _append_audit(root, record)
    return record


def verify_record(record: Any) -> dict:
    """只读校验一条 nf-plugin-sandbox-run/1 记录：record_digest 复算 + result_digest 复核。"""
    issues: list[str] = []
    if not isinstance(record, dict):
        return {"schema": RECORD_VERIFY_SCHEMA, "ok": False, "issues": ["记录不是 JSON 对象"], "record_digest": None}
    if record.get("schema") != RUN_SCHEMA:
        issues.append("schema 不是 %s" % RUN_SCHEMA)
    body = {k: v for k, v in record.items() if k != "record_digest"}
    try:
        if digest(body) != record.get("record_digest"):
            issues.append("record_digest 复算不符")
    except (CanonicalError, TypeError, ValueError, RecursionError) as exc:
        issues.append("记录不是 canonical JSON: %s" % exc)
    status = record.get("status")
    result_digest = record.get("result_digest")
    if status == "ok":
        if not isinstance(result_digest, str):
            issues.append("ok 记录缺 result_digest")
        else:
            try:
                if digest(record.get("result")) != result_digest:
                    issues.append("result_digest 与 result 复算不符")
            except (CanonicalError, TypeError, ValueError, RecursionError) as exc:
                issues.append("result 不是 canonical JSON: %s" % exc)
    else:
        if record.get("result") is not None or result_digest is not None:
            issues.append("非 ok 记录不得携带 result/result_digest")
    return {"schema": RECORD_VERIFY_SCHEMA, "ok": not issues, "issues": issues,
            "record_digest": record.get("record_digest")}


# --------------------------------------------------------------------------- 子进程 I/O 与进程树
class _PipeCapture(threading.Thread):
    """有界读取子进程管道：只保留 cap 字节，超出即回调杀进程树。"""

    def __init__(self, stream: Any, cap: int, on_exceeded: Any) -> None:
        super().__init__(daemon=True)
        self.stream = stream
        self.cap = cap
        self.on_exceeded = on_exceeded
        self.kept = bytearray()
        self.total = 0
        self.truncated = False
        self._lock = threading.Lock()

    def run(self) -> None:
        try:
            read = getattr(self.stream, "read1", None) or self.stream.read
            while True:
                chunk = read(8192)
                if not chunk:
                    break
                with self._lock:
                    self.total += len(chunk)
                    room = self.cap - len(self.kept)
                    if room > 0:
                        self.kept.extend(chunk[:room])
                    fire = self.total > self.cap and not self.truncated
                    if fire:
                        self.truncated = True
                if fire:
                    try:
                        self.on_exceeded()
                    except Exception:  # noqa: BLE001 - 线程内清理失败不影响主流程收口
                        pass
        except (OSError, ValueError):
            pass

    def info(self) -> dict:
        with self._lock:
            kept = bytes(self.kept)
            return {"bytes": int(self.total), "truncated": bool(self.truncated),
                    "preview": kept[:PREVIEW_BYTES].decode("utf-8", "replace")[:PREVIEW_CHARS]}


def _kill_tree(proc: subprocess.Popen) -> None:
    """杀进程树：Windows 用 taskkill /PID <pid> /T /F；POSIX 用 killpg(SIGKILL)；再 proc.kill() 兜底。"""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            proc.kill()
        except OSError:
            pass
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def _cleanup_workspace(ws: Path) -> None:
    for attempt in range(4):
        try:
            shutil.rmtree(ws)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.05 * (attempt + 1))
    shutil.rmtree(ws, ignore_errors=True)


def _child_env(ws: Path) -> dict:
    ws_s = str(ws)
    home = os.path.join(ws_s, "home")
    tmpdir = os.path.join(ws_s, "tmp")
    env = {"PATH": os.path.dirname(os.path.abspath(sys.executable)), "HOME": home, "USERPROFILE": home,
           "TEMP": tmpdir, "TMP": tmpdir, "TMPDIR": tmpdir}
    if os.name == "nt":
        for key in ("SYSTEMROOT", "WINDIR"):
            if os.environ.get(key):
                env[key] = os.environ[key]
    else:
        env["LANG"] = "C.UTF-8"
    return env


def _runtime_source() -> Path:
    return Path(__file__).resolve().with_name("plugin_runtime.py")


def _scan_outputs(output_dir: Path, max_output_bytes: int) -> tuple[list[dict], int, str | None]:
    entries: list[dict] = []
    total = 0
    if not output_dir.is_dir():
        return [], 0, "output 目录缺失"
    root_real = os.path.realpath(str(output_dir))
    for dirpath, dirnames, filenames in os.walk(output_dir, followlinks=False):
        for name in list(dirnames):
            full = os.path.join(dirpath, name)
            if os.path.islink(full) or not _within(full, root_real):
                return [], total, "output 内含符号链接/越界链接: %s" % name
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = Path(os.path.relpath(full, output_dir)).as_posix()
            if os.path.islink(full) or not _within(full, root_real):
                return [], total, "output 内含符号链接/越界链接: %s" % rel
            try:
                st = os.lstat(full)
                if not stat.S_ISREG(st.st_mode):
                    return [], total, "output 内含非普通文件: %s" % rel
                if len(entries) >= MAX_OUTPUT_FILES:
                    entries.append({"path": "output/" + rel, "bytes": st.st_size, "sha256": GENESIS})
                    return entries, total + st.st_size, None
                if total + st.st_size > max_output_bytes:
                    entries.append({"path": "output/" + rel, "bytes": st.st_size, "sha256": GENESIS})
                    return entries, total + st.st_size, None
                data = Path(full).read_bytes()
            except OSError as exc:
                return [], total, "output 读取失败 %s: %s" % (rel, exc)
            if len(data) != st.st_size:
                return [], total, "output 在扫描期间发生变化: %s" % rel
            entries.append({"path": "output/" + rel, "bytes": len(data), "sha256": sha256_hex(data)})
            total += len(data)
    entries.sort(key=lambda item: item["path"])
    return entries, total, None


def _collect_outputs(src_output: Path, entries: list[dict], dest: Path) -> list[str]:
    dest = dest.expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)
    collected: list[str] = []
    for entry in entries:
        parts = entry["path"][len("output/"):].split("/")
        data = src_output.joinpath(*parts).read_bytes()
        if len(data) != entry["bytes"] or sha256_hex(data) != entry["sha256"]:
            raise SandboxError("output 在收集期间发生变化: %s" % entry["path"])
        target = dest.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        collected.append(entry["path"])
    return collected


def _clean_audit_events(raw: Any) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    for item in raw[:MAX_AUDIT_EVENTS]:
        if not isinstance(item, dict):
            continue
        seq = item.get("seq")
        out.append({
            "seq": seq if _is_int(seq) else len(out) + 1,
            "event": _sanitize(item.get("event", ""), 120),
            "action": _sanitize(item.get("action", ""), 20),
            "target": _sanitize(item.get("target", ""), 300),
            "reason": _sanitize(item.get("reason", ""), 120),
        })
    return out


def _crashed_error(exit_code: Any) -> dict:
    return {"code": "plugin_crashed", "phase": "process", "type": "ProcessExit",
            "message": "子进程未产生合法结果信封（exit_code=%s）" % exit_code,
            "exit_code": exit_code if _is_int(exit_code) else -1}


# --------------------------------------------------------------------------- 主入口
def run_plugin(plugin_dir: Any, request: Any, *, consent: bool = False, root: Any = None,
               timeout_ms: int = DEFAULT_TIMEOUT_MS, max_stdout_bytes: int = DEFAULT_MAX_STDOUT_BYTES,
               max_stderr_bytes: int = DEFAULT_MAX_STDERR_BYTES,
               max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
               max_result_bytes: int = DEFAULT_MAX_RESULT_BYTES,
               collect_to: Any = None) -> dict:
    """在隔离子进程里真实运行插件目录的 entry.run(request)，返回 nf-plugin-sandbox-run/1 记录。

    consent 必须是显式 True；否则直接拒绝（不读插件目录、不起子进程）。结果记录总是追加进
    <root>/plugin-sandbox/audit.jsonl 链式审计；记录本身含 canonical record_digest。
    """
    limits = _validate_limits(timeout_ms, max_stdout_bytes, max_stderr_bytes, max_output_bytes, max_result_bytes)
    timeout_ms = limits["timeout_ms"]
    max_stdout_bytes = limits["max_stdout_bytes"]
    max_stderr_bytes = limits["max_stderr_bytes"]
    max_output_bytes = limits["max_output_bytes"]
    max_result_bytes = limits["max_result_bytes"]
    root_path = Path(root).expanduser().resolve() if root is not None else Path.cwd().resolve()
    started = time.monotonic()
    at = _now()
    run_id = "psbx-" + secrets.token_hex(6)
    consent_given = consent is True

    request_bytes: bytes | None = None
    input_digest: str | None = None
    request_error: str | None = None
    try:
        request_bytes = canonical_bytes(request)
        input_digest = sha256_hex(request_bytes)
    except (CanonicalError, TypeError, ValueError, RecursionError) as exc:
        request_error = "请求必须是 canonical JSON（禁浮点/非字符串键/超深）: %s" % exc

    def finish(**kw: Any) -> dict:
        rec = _record(run_id=run_id, at=at, limits=limits, **kw)
        rec["duration_ms"] = _now_ms_since(started)
        return _seal_and_audit(rec, root_path)

    if not consent_given:
        return finish(status="denied", plugin=None, input_digest=input_digest,
                      error={"code": "consent_required", "phase": "preflight",
                             "message": "未显式同意（consent=True）不执行插件；未读插件目录、未起子进程"})
    if request_bytes is None:
        return finish(status="invalid_request", plugin=None, input_digest=None,
                      error={"code": "invalid_request", "phase": "preflight", "message": request_error})

    plugin_path = Path(plugin_dir).expanduser()
    doc, prepared, issues = _preflight(plugin_path)
    if issues or prepared is None:
        return finish(status="invalid_manifest", plugin=None, input_digest=input_digest,
                      error={"code": "invalid_manifest", "phase": "preflight",
                             "message": _sanitize("; ".join(issues[:6]), 1000)})
    meta = prepared["meta"]
    files = prepared["files"]
    plugin_pub = {key: meta[key] for key in
                  ("id", "version", "entry", "entry_sha256", "plugin_sha256", "file_count", "bytes")}
    runtime_src = _runtime_source()
    if not runtime_src.is_file():
        raise SandboxError("缺少子进程运行时: %s" % runtime_src)
    runtime_bytes = runtime_src.read_bytes()
    runtime_sha = sha256_hex(runtime_bytes)

    ws = Path(tempfile.mkdtemp(prefix="nf-plugin-sandbox-"))
    try:
        for sub in ("plugin", "input", "output", "result", "runtime", "home", "tmp"):
            (ws / sub).mkdir()
        ok_copy, copy_issue = _copy_plugin(plugin_path, ws / "plugin", files)
        if not ok_copy:
            return finish(status="invalid_manifest", plugin=None, input_digest=input_digest,
                          error={"code": "invalid_manifest", "phase": "preflight", "message": copy_issue})
        (ws / "runtime" / "bootstrap.py").write_bytes(runtime_bytes)
        (ws / "input" / "request.json").write_bytes(request_bytes)

        cmd = [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(ws / "runtime" / "bootstrap.py"),
               "--workspace", str(ws), "--plugin-dir", str(ws / "plugin"), "--output-dir", str(ws / "output"),
               "--entry", meta["entry"], "--request", str(ws / "input" / "request.json"),
               "--result", str(ws / "result" / "envelope.json"),
               "--max-result-bytes", str(max_result_bytes)]
        popen_kwargs: dict[str, Any] = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        else:
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, cwd=str(ws), env=_child_env(ws), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **popen_kwargs)
        kill_state = {"killed": False}
        kill_lock = threading.Lock()

        def kill_child() -> None:
            with kill_lock:
                if kill_state["killed"]:
                    return
                kill_state["killed"] = True
            _kill_tree(proc)

        out_cap = _PipeCapture(proc.stdout, max_stdout_bytes, kill_child)
        err_cap = _PipeCapture(proc.stderr, max_stderr_bytes, kill_child)
        out_cap.start()
        err_cap.start()
        deadline = time.monotonic() + timeout_ms / 1000.0
        timed_out = False
        while proc.poll() is None:
            if time.monotonic() >= deadline:
                timed_out = True
                kill_child()
                break
            time.sleep(0.01)
        try:
            exit_code = proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            kill_child()
            try:
                exit_code = proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired as exc:
                _kill_tree(proc)
                raise SandboxError("子进程未能在杀进程树后退出") from exc
        for cap in (out_cap, err_cap):
            cap.join(timeout=2.0)
        if out_cap.is_alive() or err_cap.is_alive():
            kill_child()
            for stream in (proc.stdout, proc.stderr):
                try:
                    stream.close()
                except OSError:
                    pass
            out_cap.join(timeout=1.0)
            err_cap.join(timeout=1.0)
        child_pid = proc.pid
        stdout_info = out_cap.info()
        stderr_info = err_cap.info()

        result: Any = None
        result_digest: str | None = None
        error: dict | None = None
        audit_events: list[dict] = []
        denied_total = 0
        outputs: list[dict] = []
        collected: list[str] = []
        status = ""

        if timed_out:
            status = "timeout"
            error = {"code": "timeout", "phase": "run",
                     "message": "插件执行超过 timeout_ms=%d；已杀进程树" % timeout_ms}
        elif stdout_info["truncated"]:
            status = "stdout_limit"
            error = {"code": "stdout_limit", "phase": "run",
                     "message": "stdout 超过 max_stdout_bytes=%d；已杀进程树" % max_stdout_bytes}
        elif stderr_info["truncated"]:
            status = "stderr_limit"
            error = {"code": "stderr_limit", "phase": "run",
                     "message": "stderr 超过 max_stderr_bytes=%d；已杀进程树" % max_stderr_bytes}
        else:
            env_path = ws / "result" / "envelope.json"
            envelope: dict | None = None
            if not env_path.is_file():
                status = "crashed"
                error = _crashed_error(exit_code)
            else:
                raw = _read_bounded(env_path, max_result_bytes + MAX_ENVELOPE_OVERHEAD)
                if raw is None:
                    status = "invalid_result"
                    error = {"code": "invalid_result", "phase": "result",
                             "message": "结果信封超过上限或不可读"}
                elif not raw:
                    status = "crashed"
                    error = _crashed_error(exit_code)
                else:
                    try:
                        parsed = _parse_json_strict(raw.decode("utf-8"))
                        if not isinstance(parsed, dict) or parsed.get("protocol") != CHILD_PROTOCOL:
                            raise ValueError("protocol mismatch")
                        envelope = parsed
                    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
                        status = "invalid_result"
                        error = {"code": "invalid_result", "phase": "result",
                                 "message": _sanitize("子进程结果信封不可解析: %s" % exc)}
            if envelope is not None:
                audit_events = _clean_audit_events(envelope.get("audit"))
                dt = envelope.get("denied_total")
                denied_total = dt if _is_int(dt) and dt >= 0 else 0
                env_error = envelope.get("error") if isinstance(envelope.get("error"), dict) else {}
                env_status = envelope.get("status")
                if env_status == "ok" and denied_total == 0:
                    cand = envelope.get("result")
                    cand_digest = None
                    cand_bytes = None
                    try:
                        cand_digest = digest(cand)
                        cand_bytes = canonical_bytes(cand)
                    except (CanonicalError, TypeError, ValueError, RecursionError) as exc:
                        status = "invalid_result"
                        error = {"code": "invalid_result", "phase": "result",
                                 "message": _sanitize("插件返回值不是 canonical JSON: %s" % exc)}
                    if cand_digest is not None and cand_bytes is not None:
                        if cand_digest != envelope.get("result_digest"):
                            status = "invalid_result"
                            error = {"code": "invalid_result", "phase": "result",
                                     "message": "result_digest 与返回值复算不符"}
                        elif len(cand_bytes) > max_result_bytes:
                            status = "result_limit"
                            error = {"code": "result_limit", "phase": "result",
                                     "message": "result %d bytes > max_result_bytes %d" % (len(cand_bytes), max_result_bytes)}
                        else:
                            status = "ok"
                            result = cand
                            result_digest = cand_digest
                elif env_status == "denied" or denied_total > 0:
                    status = "denied"
                    if env_status == "denied":
                        deny_msg = env_error.get("message") or "sandbox audit denied action(s)"
                    else:
                        deny_msg = "sandbox audit recorded %d denial(s); plugin error: %s" % (
                            denied_total, env_error.get("message") or env_status)
                    error = {"code": "audit_denied", "phase": _sanitize(env_error.get("phase") or "run", 40),
                             "type": _sanitize(env_error.get("type") or "SandboxViolation", 120),
                             "message": _sanitize(deny_msg)}
                elif env_status == "error":
                    status = "error"
                    error = {"code": "plugin_exception", "phase": _sanitize(env_error.get("phase") or "run", 40),
                             "type": _sanitize(env_error.get("type") or "Exception", 120),
                             "message": _sanitize(env_error.get("message") or "")}
                elif env_status == "invalid_result":
                    status = "invalid_result"
                    error = {"code": "invalid_result", "phase": _sanitize(env_error.get("phase") or "serialize", 40),
                             "type": _sanitize(env_error.get("type") or "ValueError", 120),
                             "message": _sanitize(env_error.get("message") or "")}
                elif env_status == "result_limit":
                    status = "result_limit"
                    error = {"code": "result_limit", "phase": _sanitize(env_error.get("phase") or "serialize", 40),
                             "type": _sanitize(env_error.get("type") or "ResultTooLarge", 120),
                             "message": _sanitize(env_error.get("message") or "")}
                elif env_status == "harness_error":
                    status = "harness_error"
                    error = {"code": "harness_error", "phase": _sanitize(env_error.get("phase") or "preflight", 40),
                             "type": _sanitize(env_error.get("type") or "Exception", 120),
                             "message": _sanitize(env_error.get("message") or "")}
                else:
                    status = "invalid_result"
                    error = {"code": "invalid_result", "phase": "result",
                             "message": _sanitize("未知的子进程信封状态: %r" % (env_status,))}

        if status == "ok":
            out_entries, out_total, out_issue = _scan_outputs(ws / "output", max_output_bytes)
            if out_issue or len(out_entries) > MAX_OUTPUT_FILES or out_total > max_output_bytes:
                status = "output_limit"
                outputs = []
                error = {"code": "output_limit", "phase": "output",
                         "message": out_issue or ("output %d 字节 / %d 文件超过上限（max_output_bytes=%d, max_output_files=%d）"
                                                  % (out_total, len(out_entries), max_output_bytes, MAX_OUTPUT_FILES))}
            else:
                outputs = out_entries
        if status == "ok" and collect_to is not None:
            try:
                collected = _collect_outputs(ws / "output", outputs, Path(collect_to))
            except OSError as exc:
                raise SandboxError("收集 output 失败: %s" % exc) from exc
        if status != "ok":
            result = None
            result_digest = None
            outputs = []
            collected = []

        return finish(status=status, plugin=plugin_pub, input_digest=input_digest, result=result,
                      result_digest=result_digest, error=error, audit_events=audit_events,
                      denied_total=denied_total, outputs=outputs, collected=collected,
                      stdout=stdout_info, stderr=stderr_info, child_pid=child_pid, spawned=True,
                      consent=True, runtime_sha256=runtime_sha)
    finally:
        _cleanup_workspace(ws)


# --------------------------------------------------------------------------- 独立 CLI 入口
def _exit_code(status: str) -> int:
    if status == "ok":
        return 0
    if status in ("denied", "timeout", "stdout_limit", "stderr_limit", "output_limit",
                  "result_limit", "crashed"):
        return 3
    return 1


def _load_request_arg(raw: str) -> Any:
    if raw == "-":
        text = sys.stdin.read()
    elif raw.startswith("@"):
        text = Path(raw[1:]).expanduser().read_text(encoding="utf-8")
    else:
        text = raw
    return _parse_json_strict(text)


def _print_record_human(record: dict) -> None:
    plugin = record.get("plugin") or {}
    lines = ["plugin-sandbox: status=%s plugin=%s@%s plugin_sha256=%s input_digest=%s result_digest=%s duration_ms=%d" % (
        record["status"], plugin.get("id", "-"), plugin.get("version", "-"),
        plugin.get("plugin_sha256", "-"), record.get("input_digest") or "-",
        record.get("result_digest") or "-", record["duration_ms"])]
    err = record.get("error")
    if isinstance(err, dict):
        lines.append("  error: %s [%s] %s" % (err.get("code"), err.get("phase"), err.get("message")))
    if record.get("result") is not None:
        lines.append("  result: " + _canonical_line(record["result"]))
    for item in record.get("outputs") or []:
        lines.append("  output: %s %d bytes sha256=%s" % (item["path"], item["bytes"], item["sha256"]))
    if record.get("collected"):
        lines.append("  collected: " + ", ".join(record["collected"]))
    sys.stdout.write("\n".join(lines) + "\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nf-plugin-sandbox",
        description="真插件代码执行沙箱（隔离子进程 + sys.addaudithook；独立入口，不接 nf 注册表）")
    sub = parser.add_subparsers(dest="command", required=True)
    rp = sub.add_parser("run", help="在隔离子进程中真实运行插件 run(request)（缺省无 consent 拒绝）")
    rp.add_argument("--plugin", required=True, help="插件目录（含 manifest.json 与 entry .py）")
    rp.add_argument("--request", required=True, help="请求 JSON：内联 JSON、@FILE 或 -（stdin）")
    rp.add_argument("--consent", action="store_true", help="显式同意执行用户提供的插件代码")
    rp.add_argument("--bundle-manifest", default=None, help="可选：nf-plugin-bundle/1 manifest 路径；配合 --contract 做端口契约预检（声明不匹配则拒绝执行）")
    rp.add_argument("--contract", default=None, help="可选：要求 bundle.ports.provides 明确声明的合同 id")
    rp.add_argument("--route-plan", default=None, help="可选：nf-port-route-plan/1 文件；要求 bundle 的 provider 是 chosen，并用其 chosen 合同")
    rp.add_argument("--reenter-asset", action="store_true", help="显式 opt-in：成功记录按选中的合同生成候选资产写入账本（只 candidate，不自动 accept）")
    rp.add_argument("--root", default=None, help="审计根（默认 cwd；日志 <root>/plugin-sandbox/audit.jsonl）")
    rp.add_argument("--out", dest="collect_to", default=None, help="成功时把 output/ 文件复制到该目录")
    rp.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    rp.add_argument("--max-stdout-bytes", type=int, default=DEFAULT_MAX_STDOUT_BYTES)
    rp.add_argument("--max-stderr-bytes", type=int, default=DEFAULT_MAX_STDERR_BYTES)
    rp.add_argument("--max-output-bytes", type=int, default=DEFAULT_MAX_OUTPUT_BYTES)
    rp.add_argument("--max-result-bytes", type=int, default=DEFAULT_MAX_RESULT_BYTES)
    rp.add_argument("--json", action="store_true", help="输出单行 canonical JSON 运行记录")
    va = sub.add_parser("verify-audit", help="只读校验审计日志链")
    va.add_argument("--root", default=None)
    va.add_argument("--json", action="store_true")
    vr = sub.add_parser("verify-record", help="只读校验 nf-plugin-sandbox-run/1 记录")
    vr.add_argument("--record", required=True, help="记录 JSON 文件")
    vr.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "run":
        try:
            request = _load_request_arg(args.request)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            if args.json:
                sys.stdout.write(_canonical_line({"ok": False, "error": {"code": "invalid_request", "message": str(exc)}}) + "\n")
            else:
                sys.stderr.write("plugin-sandbox: 请求 JSON 非法: %s\n" % exc)
            return 2
        def _port_error(code: str, message: str) -> int:
            if args.json:
                sys.stdout.write(_canonical_line({"ok": False, "error": {"code": code, "message": message}}) + "\n")
            else:
                sys.stderr.write("plugin-sandbox: 端口契约预检失败 [%s]: %s\n" % (code, message))
            return 2
        if args.route_plan and args.contract:
            return _port_error("route_plan_conflicts_with_contract", "--route-plan 与 --contract 不能同时提供")
        if args.route_plan and not args.bundle_manifest:
            return _port_error("route_plan_requires_bundle", "--route-plan 需要同时提供 --bundle-manifest")
        if args.reenter_asset and not (args.bundle_manifest and (args.contract or args.route_plan)):
            return _port_error("reenter_requires_port_contract", "--reenter-asset 需要 --bundle-manifest 以及 --contract 或 --route-plan")
        bundle_manifest_doc = None
        effective_contract = None
        if args.bundle_manifest or args.contract or args.route_plan:
            if not (args.bundle_manifest and (args.contract or args.route_plan)):
                return _port_error("port_arguments_incomplete", "--bundle-manifest 与 --contract/--route-plan 必须同时提供")
            try:
                bundle_obj = _parse_json_strict(Path(args.bundle_manifest).expanduser().read_text(encoding="utf-8"))
                bundle_manifest_doc = bundle_obj
            except (OSError, ValueError, UnicodeDecodeError, RecursionError) as exc:
                return _port_error("invalid_bundle_manifest", str(exc))
            if args.route_plan:
                try:
                    plan_obj = _parse_json_strict(Path(args.route_plan).expanduser().read_text(encoding="utf-8"))
                    from .plugin_port_invoke import selected_plugin_contract
                    selected = selected_plugin_contract(plan_obj, bundle_obj)
                except (OSError, ValueError, UnicodeDecodeError, RecursionError) as exc:
                    return _port_error("invalid_route_plan", str(exc))
                if not selected.get("ok"):
                    return _port_error(str(selected.get("code")), str(selected.get("message")))
                effective_contract = selected["contract"]
            else:
                try:
                    gate = contract_gate(bundle_obj, args.contract)
                except (ValueError, RecursionError) as exc:
                    return _port_error("invalid_bundle_manifest", str(exc))
                if not gate.get("ok"):
                    return _port_error(str(gate.get("code")), str(gate.get("message")))
                effective_contract = args.contract
        try:
            record = run_plugin(args.plugin, request, consent=bool(args.consent), root=args.root,
                                timeout_ms=args.timeout_ms, max_stdout_bytes=args.max_stdout_bytes,
                                max_stderr_bytes=args.max_stderr_bytes, max_output_bytes=args.max_output_bytes,
                                max_result_bytes=args.max_result_bytes, collect_to=args.collect_to)
        except SandboxError as exc:
            if args.json:
                sys.stdout.write(_canonical_line({"ok": False, "error": {"code": "sandbox_host_error", "message": str(exc)}}) + "\n")
            else:
                sys.stderr.write("plugin-sandbox: 宿主侧失败: %s\n" % exc)
            return 2
        reentry = None
        if args.reenter_asset and record.get("status") == "ok":
            try:
                from .plugin_port_asset import candidate_from_record
                from . import core as core_bridge
                asset = candidate_from_record(bundle_manifest_doc, record, effective_contract)
                root_path = Path(args.root).expanduser().resolve() if args.root is not None else Path.cwd().resolve()
                reentry = core_bridge.call_ok("asset-ledger-propose", {"root": str(root_path), "asset": asset})
            except Exception as exc:
                if args.json:
                    sys.stdout.write(_canonical_line({"ok": False, "error": {"code": "reentry_failed", "message": str(exc)}}) + "\n")
                else:
                    sys.stderr.write("plugin-sandbox: 回灌候选资产失败: %s\n" % exc)
                return 2
        if args.json:
            out_doc = {"schema": "nf-plugin-sandbox-port-run/1", "record": record, "reentry": reentry} if reentry is not None else record
            sys.stdout.write(_canonical_line(out_doc) + "\n")
        else:
            _print_record_human(record)
            if reentry is not None:
                sys.stdout.write("reentry candidate: %s (status=%s)\n" % (reentry.get("id"), reentry.get("status")))
        return _exit_code(record["status"])
    if args.command == "verify-audit":
        report = verify_audit_log(args.root)
        if args.json:
            sys.stdout.write(_canonical_line(report) + "\n")
        else:
            sys.stdout.write("plugin-sandbox audit: ok=%s exists=%s count=%d issues=%d\n" % (
                report["ok"], report["exists"], report["count"], len(report["issues"])))
            for issue in report["issues"]:
                sys.stdout.write("  - %s\n" % issue)
        return 0 if report["ok"] else 1
    if args.command == "verify-record":
        try:
            text = Path(args.record).expanduser().read_text(encoding="utf-8")
            record_obj = _parse_json_strict(text)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            if args.json:
                sys.stdout.write(_canonical_line({"ok": False, "error": {"code": "invalid_record_file", "message": str(exc)}}) + "\n")
            else:
                sys.stderr.write("plugin-sandbox: 记录文件不可读/JSON 非法: %s\n" % exc)
            return 2
        report = verify_record(record_obj)
        if args.json:
            sys.stdout.write(_canonical_line(report) + "\n")
        else:
            sys.stdout.write("plugin-sandbox record: ok=%s record_digest=%s issues=%d\n" % (
                report["ok"], report["record_digest"], len(report["issues"])))
            for issue in report["issues"]:
                sys.stdout.write("  - %s\n" % issue)
        return 0 if report["ok"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
