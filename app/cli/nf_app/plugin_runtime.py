"""nf-plugin-sandbox 子进程侧运行时（自包含，仅标准库；不得 import 工作区模块）。

由 plugin_sandbox.py 复制到临时 workspace 的 runtime/bootstrap.py，以
`python -I -S -B -X utf8 runtime/bootstrap.py ...` 启动：-I 隔离模式（不读 PYTHON* 环境变量、
不把脚本目录/用户 site-packages 加进 sys.path），-S 不导入 site，-B 不写字节码。

安全边界（best-effort，非内核级隔离；同用户同进程内的 Python 审计钩子）：
- 安装 sys.addaudithook 拦截危险动作：socket/http/urllib 网络、subprocess/os.system/os.exec/spawn、
  ctypes/_winapi/winreg 等原生或子进程逃生口、写 output/ 之外任何路径、读 workspace 与 Python
  标准库之外任何路径、改环境变量、chdir 出 workspace、符号链接/硬链接。
- 结果协议写入父进程预开的结果文件（hook 安装之前打开）；插件向 stdout/stderr 打印不会污染协议。
- 插件返回必须是 canonical JSON（对象/数组/字符串/整数/布尔/null；禁浮点，深度 <= 64）。

已知边界（诚实披露，见 plan §边界）：审计钩子挡不住插件用 os._exit 直接退出（父进程记为 crashed）、
挡不住同用户进程内通过未审计的 C 扩展或解释器私有接口逃逸；不是 OS 级/内核级沙箱。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import sys
import threading
import time

PROTOCOL = "nf-plugin-sandbox-child/1"
MAX_AUDIT_EVENTS = 200
MAX_TARGET_CHARS = 300
MAX_MESSAGE_CHARS = 2000
MAX_JSON_DEPTH = 64
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND

#: 这些模块是绕过 Python 级审计的原生逃生口（ctypes 直接调 Win32、_winapi.CreateProcess、
#: winreg 改注册表等）；在 import 事件就拒绝。os / subprocess / socket 等普通模块允许导入，
#: 危险动作在其审计事件上拒绝（例如 os.system、subprocess.Popen、socket.__new__）。
IMPORT_DENY = frozenset({
    "ctypes", "_ctypes", "cffi", "_cffi_backend", "winreg", "_winreg", "_winapi",
    "_xxsubinterpreters", "_interpreters", "_testcapi", "_testinternalcapi",
})

#: 危险动作审计事件前缀（event == prefix 或 event.startswith(prefix)）。
DENY_EVENT_PREFIXES = (
    "socket.", "subprocess.", "ctypes.", "http.client.", "urllib.", "ftplib.", "smtplib.", "poplib.",
    "imaplib.", "nntplib.", "telnetlib.", "webbrowser.", "pty.", "winreg.", "msilib.",
    "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.kill", "os.putenv",
    "os.unsetenv", "os.startfile", "os.add_dll_directory", "os.listdrives", "os.listmounts",
    "os.listvolumes",
)

#: 只允许发生在 output/ 内的路径修改事件 -> 拒绝原因。
PATH_WRITE_EVENTS = {
    "os.remove": "modify_outside_output",
    "os.rmdir": "modify_outside_output",
    "os.mkdir": "modify_outside_output",
    "os.chmod": "modify_outside_output",
    "os.chown": "modify_outside_output",
    "os.truncate": "modify_outside_output",
    "os.utime": "modify_outside_output",
    "os.chflags": "modify_outside_output",
    "os.lchflags": "modify_outside_output",
    "os.lchmod": "modify_outside_output",
}


class SandboxViolation(PermissionError):
    """审计钩子拒绝了一个动作。"""


class PluginContractError(Exception):
    """插件入口没有可调用的 run(request)。"""


def _safe_text(value, limit=MAX_MESSAGE_CHARS):
    text = str(value)
    text = text.encode("utf-8", "replace").decode("utf-8")
    return text[:limit]


def _display(raw, limit=MAX_TARGET_CHARS):
    if isinstance(raw, bytes):
        try:
            raw = os.fsdecode(raw)
        except (ValueError, UnicodeError):
            raw = repr(raw)
    if not isinstance(raw, str):
        raw = repr(raw)
    return _safe_text(raw, limit)


def _norm(path):
    return os.path.normcase(os.path.normpath(path))


def _real(path):
    try:
        return _norm(os.path.realpath(path))
    except (OSError, ValueError):
        return None


def _is_write_open(mode, flags):
    if isinstance(mode, str) and any(ch in mode for ch in "wax+"):
        return True
    if isinstance(flags, int) and (flags & WRITE_FLAGS):
        return True
    return False


def _check_canonical(value, depth, path):
    if depth > MAX_JSON_DEPTH:
        raise ValueError("JSON 深度超过 %d: %s" % (MAX_JSON_DEPTH, path))
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        raise ValueError("禁止浮点（canonical 只允许整数）: %s" % path)
    if isinstance(value, str):
        return
    if isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _check_canonical(item, depth + 1, "%s/%d" % (path, i))
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("对象键必须是字符串: %s/%r" % (path, key))
            _check_canonical(item, depth + 1, "%s/%s" % (path, key))
        return
    raise ValueError("不支持的类型 %s: %s" % (type(value).__name__, path))


def _canonical_bytes(value):
    _check_canonical(value, 0, "")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


class _Guard:
    """审计钩子状态：拒绝网络/子进程/原生逃生口，限定可读写路径。"""

    def __init__(self, workspace, output_dir, plugin_dir):
        self.workspace = _norm(workspace)
        self.output_dir = _norm(output_dir)
        self.plugin_dir = _norm(plugin_dir)
        roots = [self.workspace]
        for entry in list(sys.path):
            if entry:
                roots.append(entry)
        roots.extend([sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix])
        found = set()
        for entry in roots:
            try:
                if entry and os.path.exists(entry):
                    real = _real(entry)
                    if real:
                        found.add(real)
            except (OSError, ValueError):
                continue
        self.read_roots = tuple(sorted(found))
        self.local = threading.local()
        self.events = []
        self.denied_total = 0
        self.allowed_writes = 0

    def _record(self, event, action, target, reason):
        if len(self.events) < MAX_AUDIT_EVENTS:
            self.events.append({
                "seq": len(self.events) + 1,
                "event": _safe_text(event, 120),
                "action": action,
                "target": _safe_text(target, MAX_TARGET_CHARS),
                "reason": _safe_text(reason, 120),
            })

    def _deny(self, event, target, reason):
        self.denied_total += 1
        self._record(event, "deny", target, reason)
        raise SandboxViolation("sandbox denied %s (%s): %s" % (event, reason, _safe_text(target, 120)))

    def hook(self, event, args):
        if getattr(self.local, "busy", False):
            return
        self.local.busy = True
        try:
            self._handle(event, args)
        finally:
            self.local.busy = False

    def _resolve(self, raw):
        if isinstance(raw, bytes):
            try:
                raw = os.fsdecode(raw)
            except (ValueError, UnicodeError):
                return None
        if not isinstance(raw, str) or not raw or "\x00" in raw:
            return None
        try:
            return _norm(os.path.realpath(os.path.abspath(raw)))
        except (OSError, ValueError):
            return None

    @staticmethod
    def _under(path, root):
        return path == root or path.startswith(root + os.sep)

    def _inside_any(self, path, roots):
        return any(self._under(path, root) for root in roots)

    def _handle(self, event, args):  # noqa: C901 - 审计事件分派器，逐类拒绝
        if event == "import":
            name = args[0] if args else ""
            top = str(name).split(".")[0]
            if top in IMPORT_DENY:
                self._deny(event, str(name), "dangerous_import_denied")
            return
        if event == "open":
            path = args[0] if len(args) > 0 else None
            mode = args[1] if len(args) > 1 else None
            flags = args[2] if len(args) > 2 else None
            if isinstance(path, int):
                if path in (0, 1, 2):
                    return
                self._deny(event, "fd:%d" % path, "fd_open_denied")
            resolved = self._resolve(path)
            if resolved is None:
                self._deny(event, _display(path), "invalid_path")
            if _is_write_open(mode, flags):
                if not self._under(resolved, self.output_dir):
                    self._deny(event, _display(path), "write_outside_output")
                self.allowed_writes += 1
                self._record(event, "allow_write", _display(path), "write_inside_output")
            elif not self._inside_any(resolved, self.read_roots):
                self._deny(event, _display(path), "read_outside_sandbox")
            return
        if event == "io.open_code":
            raw = args[0] if args else None
            resolved = self._resolve(raw)
            if resolved is None or not self._inside_any(resolved, self.read_roots):
                self._deny(event, _display(raw), "read_outside_sandbox")
            return
        if event in ("os.listdir", "os.scandir"):
            raw = args[0] if args else "."
            if raw is None:
                raw = "."
            resolved = self._resolve(raw)
            if resolved is None or not self._inside_any(resolved, self.read_roots):
                self._deny(event, _display(raw), "list_outside_sandbox")
            return
        if event == "os.rename":
            for raw in (args[0], args[1]) if len(args) >= 2 else ():
                resolved = self._resolve(raw)
                if resolved is None or not self._under(resolved, self.output_dir):
                    self._deny(event, _display(raw), "modify_outside_output")
            return
        if event in ("os.symlink", "os.link"):
            raw = args[1] if len(args) > 1 else (args[0] if args else "")
            self._deny(event, _display(raw), "link_denied")
        if event == "os.chdir":
            raw = args[0] if args else None
            resolved = self._resolve(raw)
            if resolved is None or not self._under(resolved, self.workspace):
                self._deny(event, _display(raw), "chdir_outside_workspace")
            return
        if event in PATH_WRITE_EVENTS:
            raw = args[0] if args else None
            resolved = self._resolve(raw)
            if resolved is None or not self._under(resolved, self.output_dir):
                self._deny(event, _display(raw), PATH_WRITE_EVENTS[event])
            self.allowed_writes += 1
            self._record(event, "allow_write", _display(raw), "write_inside_output")
            return
        for prefix in DENY_EVENT_PREFIXES:
            if event == prefix or event.startswith(prefix):
                self._deny(event, _safe_text(repr(args), MAX_TARGET_CHARS), "dangerous_action_denied")
        # 其余事件（exec/compile/普通 import 等）放行。


def _load_entry(plugin_dir, entry):
    path = os.path.join(plugin_dir, *entry.split("/"))
    spec = importlib.util.spec_from_file_location("nf_sandbox_plugin_entry", path)
    if spec is None or spec.loader is None:
        raise ImportError("无法加载插件入口: %s" % entry)
    module = importlib.util.module_from_spec(spec)
    sys.modules["nf_sandbox_plugin_entry"] = module
    spec.loader.exec_module(module)
    return module


def _parse_args(argv):
    opts = {}
    i = 0
    while i < len(argv):
        key = argv[i]
        if not key.startswith("--") or i + 1 >= len(argv):
            raise ValueError("bad runtime argument: %r" % key)
        opts[key[2:].replace("-", "_")] = argv[i + 1]
        i += 2
    return opts


def main(argv=None):
    started = time.perf_counter()
    opts = _parse_args(list(argv or []))
    workspace = os.path.realpath(opts["workspace"])
    plugin_dir = os.path.realpath(opts["plugin_dir"])
    output_dir = os.path.realpath(opts["output_dir"])
    entry = opts["entry"]
    max_result_bytes = int(opts["max_result_bytes"])
    result_fh = open(opts["result"], "wb")  # 必须在 addaudithook 之前打开
    guard = None
    phase = "preflight"
    status = "ok"
    result = None
    error = None
    result_bytes = None
    try:
        os.chdir(workspace)
        with open(opts["request"], "rb") as fh:
            request = json.loads(fh.read().decode("utf-8"))
        phase = "setup"
        guard = _Guard(workspace, output_dir, plugin_dir)
        entry_dir = os.path.dirname(os.path.join(plugin_dir, *entry.split("/")))
        sys.path.insert(0, entry_dir)
        if os.path.normcase(entry_dir) != os.path.normcase(plugin_dir):
            sys.path.insert(1, plugin_dir)
        # 这两个模块可能在解释器启动/运行时导入阶段已被预载；从 sys.modules 移除后，
        # 插件的 import 会重新触发 import 审计事件并被 IMPORT_DENY 拒绝（否则 _winapi.CreateProcess
        # 可绕过 subprocess.Popen 审计）。
        for preloaded in ("_winapi", "winreg"):
            sys.modules.pop(preloaded, None)
        sys.addaudithook(guard.hook)
        try:
            phase = "import"
            module = _load_entry(plugin_dir, entry)
            run_fn = getattr(module, "run", None)
            if not callable(run_fn):
                raise PluginContractError("entry 必须定义可调用的 run(request)")
            phase = "run"
            value = run_fn(request)
            phase = "serialize"
            try:
                result_bytes = _canonical_bytes(value)
            except Exception as exc:  # noqa: BLE001 - 插件返回值不可 canonical
                status = "invalid_result"
                error = {"type": type(exc).__name__, "message": _safe_text(exc), "phase": phase}
                result_bytes = None
            if result_bytes is not None:
                if len(result_bytes) > max_result_bytes:
                    status = "result_limit"
                    error = {"type": "ResultTooLarge", "phase": phase,
                             "message": "result %d bytes > max_result_bytes %d" % (len(result_bytes), max_result_bytes)}
                    result_bytes = None
                else:
                    result = value
        except SandboxViolation as exc:
            status = "denied"
            error = {"type": "SandboxViolation", "message": _safe_text(exc), "phase": phase}
        except BaseException as exc:  # noqa: BLE001 - 含 SystemExit/KeyboardInterrupt，统一映射
            status = "error"
            error = {"type": type(exc).__name__, "message": _safe_text(exc), "phase": phase}
        if guard is not None and status == "ok" and guard.denied_total > 0:
            status = "denied"
            result = None
            result_bytes = None
            error = {"type": "SandboxViolation", "phase": phase,
                     "message": "plugin caught %d sandbox denial(s); run marked denied" % guard.denied_total}
    except BaseException as exc:  # noqa: BLE001 - 运行时自身错误也要写回信封
        status = "harness_error"
        result = None
        result_bytes = None
        error = {"type": type(exc).__name__, "message": _safe_text(exc), "phase": phase}
    envelope = {
        "protocol": PROTOCOL,
        "status": status,
        "result": result if status == "ok" else None,
        "result_digest": hashlib.sha256(result_bytes).hexdigest() if status == "ok" and result_bytes is not None else None,
        "error": error,
        "audit": guard.events if guard is not None else [],
        "denied_total": guard.denied_total if guard is not None else 0,
        "allowed_writes": guard.allowed_writes if guard is not None else 0,
        "phase": phase,
        "duration_ms": int((time.perf_counter() - started) * 1000),
    }
    try:
        payload = json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode("utf-8", "replace")
        result_fh.write(payload)
        result_fh.flush()
    except BaseException:  # noqa: BLE001 - 父进程会以 crashed/invalid_result 收口
        pass
    finally:
        try:
            result_fh.close()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
