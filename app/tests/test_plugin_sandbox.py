"""task-200 真插件代码执行沙箱（nf-plugin-sandbox/1）：真实运行样例 + 恶意矩阵 + 摘要/审计。

覆盖：consent 缺省拒绝（不读插件、不 spawn、不建 workspace）→ 显式 consent=True 才真实执行；
word_count / json_transform / output_writer / env_probe 真实插件 run(request) 在独立
python -I -S -B -X utf8 子进程里运行并返回 canonical JSON；插件目录只读副本、input 只读、仅
output/ 可写、受限 env/cwd/sys.path；恶意矩阵：socket/urllib 网络、subprocess、os.system/os.exec、
ctypes、读宿主敏感文件/列举宿主目录、写宿主/写 output 外/逃逸/写插件目录、删宿主、import 宿主
工作区模块、吞掉拒绝仍 fail-closed、无限循环超时杀进程树、os._exit crashed、异常/语法错/无 run、
大 stdout（sys.stdout 与 os.write(1)）/大 stderr、大 output 文件、大 result、浮点结果、非 canonical
请求、非法 manifest 矩阵、符号链接；canonical input_digest/result_digest/record_digest/hash 链审计
与篡改 fail-closed；独立 CLI 入口（未接注册表）。全程 isolated tmp_path，无网络。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import CLI_DIR, FIXTURES, REPO

sys.path.insert(0, str(CLI_DIR))
from nf_app import plugin_sandbox as psbx  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402

FX = FIXTURES / "plugin_sandbox"
NL = bytes([10])


# --------------------------------------------------------------------------- helpers
def _run(tmp_path, fixture, request=None, **kwargs):
    kwargs.setdefault("consent", True)
    return psbx.run_plugin(FX / fixture, {} if request is None else request, root=tmp_path, **kwargs)


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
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


def _denials(rec):
    return [e for e in rec["audit_events"] if e["action"] == "deny"]


def _manifest(**over):
    base = {"schema": "nf-plugin-sandbox-manifest/1", "id": "probe.manifest", "version": "1.0.0", "entry": "plugin.py"}
    base.update(over)
    return base


def _mk_plugin(tmp_path, manifest_doc=None, raw_manifest=None,
               plugin_text='def run(request):\n    return {"ok": 1}\n', name="p"):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "plugin.py").write_text(plugin_text, encoding="utf-8", newline="\n")
    if raw_manifest is not None:
        (folder / "manifest.json").write_text(raw_manifest, encoding="utf-8", newline="\n")
    elif manifest_doc is not None:
        (folder / "manifest.json").write_text(json.dumps(manifest_doc), encoding="utf-8", newline="\n")
    return folder


# --------------------------------------------------------------------------- consent / 样例成功
def test_consent_required_by_default(tmp_path):
    rec = psbx.run_plugin(FX / "word_count", {"text": "a b"}, root=tmp_path)
    assert rec["ok"] is False and rec["status"] == "denied"
    assert rec["error"]["code"] == "consent_required"
    assert rec["plugin"] is None and rec["result"] is None and rec["result_digest"] is None
    assert rec["sandbox"]["spawned"] is False and rec["sandbox"]["consent"] is False
    assert rec["sandbox"]["child_pid"] is None and rec["sandbox"]["runtime_sha256"] is None
    assert rec["stdout"] == {"bytes": 0, "truncated": False, "preview": ""}
    assert rec["input_digest"] == digest({"text": "a b"})
    assert psbx.verify_record(rec)["ok"] is True
    audit = psbx.verify_audit_log(tmp_path)
    assert audit["ok"] is True and audit["count"] == 1
    line = json.loads((tmp_path / "plugin-sandbox" / "audit.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert line["status"] == "denied" and line["plugin_sha"] is None and line["consent"] is False
    # 只有布尔 True 才算同意（truthy 字符串不算）
    rec2 = psbx.run_plugin(FX / "word_count", {"text": "a b"}, consent="yes", root=tmp_path)
    assert rec2["status"] == "denied" and rec2["error"]["code"] == "consent_required"
    assert psbx.verify_audit_log(tmp_path)["count"] == 2


def test_consent_gate_does_not_touch_plugin_dir(tmp_path):
    missing = tmp_path / "no-such-plugin-dir"
    rec = psbx.run_plugin(missing, {"x": 1}, root=tmp_path / "root")
    assert rec["status"] == "denied" and rec["error"]["code"] == "consent_required"
    assert rec["plugin"] is None and rec["sandbox"]["spawned"] is False
    assert psbx.verify_audit_log(tmp_path / "root")["ok"] is True


def test_entry_in_subdirectory_can_import_sibling(tmp_path):
    folder = tmp_path / "nested"
    (folder / "src").mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps(_manifest(entry="src/main.py")), encoding="utf-8", newline="\n")
    (folder / "src" / "helper.py").write_text("def twice(n):\n    return n * 2\n", encoding="utf-8", newline="\n")
    (folder / "src" / "main.py").write_text(
        'import helper\n\n\ndef run(request):\n    return {"v": helper.twice(request["n"])}\n',
        encoding="utf-8", newline="\n")
    rec = psbx.run_plugin(folder, {"n": 21}, consent=True, root=tmp_path / "root")
    assert rec["status"] == "ok", rec["error"]
    assert rec["result"] == {"v": 42} and rec["plugin"]["entry"] == "src/main.py"
    assert rec["plugin"]["file_count"] == 3
    assert psbx.verify_record(rec)["ok"] is True


def test_word_count_runs_for_real_with_output_and_digests(tmp_path):
    request = {"text": "Hello hello world. Again HELLO!"}
    out_dir = tmp_path / "collected"
    rec = psbx.run_plugin(FX / "word_count", request, consent=True, root=tmp_path, collect_to=out_dir)
    assert rec["status"] == "ok" and rec["ok"] is True and rec["error"] is None, rec["error"]
    expected = {"words": 5, "chars": 31, "unique": 3, "output": "output/summary.json"}
    assert rec["result"] == expected
    assert rec["result_digest"] == digest(expected)
    assert rec["input_digest"] == digest(request)
    plugin = rec["plugin"]
    assert plugin["id"] == "example.word_count" and plugin["version"] == "1.0.0" and plugin["entry"] == "plugin.py"
    # 独立复算 plugin_sha256：按相对路径排序，每行 "path\tsha256\n"
    manual = ""
    for rel in ("helper.py", "manifest.json", "plugin.py"):
        manual += "%s\t%s\n" % (rel, hashlib.sha256((FX / "word_count" / rel).read_bytes()).hexdigest())
    assert plugin["plugin_sha256"] == hashlib.sha256(manual.encode("utf-8")).hexdigest()
    assert plugin["entry_sha256"] == hashlib.sha256((FX / "word_count" / "plugin.py").read_bytes()).hexdigest()
    assert plugin["file_count"] == 3
    summary = {"words": 5, "chars": 31, "unique": 3}
    summary_bytes = canonical_bytes(summary) + NL
    assert rec["outputs"] == [{"path": "output/summary.json", "bytes": len(summary_bytes),
                               "sha256": sha256_hex(summary_bytes)}]
    assert rec["collected"] == ["output/summary.json"]
    assert (out_dir / "summary.json").read_bytes() == summary_bytes
    assert rec["stdout"] == {"bytes": 0, "truncated": False, "preview": ""}
    assert rec["stderr"] == {"bytes": 0, "truncated": False, "preview": ""}
    sandbox = rec["sandbox"]
    assert sandbox["engine"] == "nf-plugin-sandbox/1" and sandbox["spawned"] is True
    assert sandbox["consent"] is True and sandbox["kernel_isolation"] is False
    assert "audithook" in sandbox["isolation"]
    assert isinstance(sandbox["child_pid"], int) and sandbox["child_pid"] > 0
    assert len(sandbox["runtime_sha256"]) == 64
    assert rec["denied_total"] == 0 and _denials(rec) == []
    assert psbx.verify_record(rec)["ok"] is True and rec["record_digest"] == digest(
        {k: v for k, v in rec.items() if k != "record_digest"})
    audit = psbx.verify_audit_log(tmp_path)
    assert audit["ok"] is True and audit["count"] == 1
    line = json.loads((tmp_path / "plugin-sandbox" / "audit.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert line["schema"] == "nf-plugin-sandbox-audit/1" and line["seq"] == 1 and line["prev_digest"] == "0" * 64
    assert line["plugin_sha"] == plugin["plugin_sha256"]
    assert line["input_digest"] == rec["input_digest"] and line["result_digest"] == rec["result_digest"]
    assert line["status"] == "ok" and line["ok"] is True and line["error_code"] is None
    assert line["run_digest"] == rec["record_digest"] and line["consent"] is True
    assert line["entry_digest"] == audit["tail_digest"]


def test_json_transform_deterministic_digests_and_chained_audit(tmp_path):
    request = {"values": [1, 2, -4], "scale": 3}
    r1 = _run(tmp_path, "json_transform", request)
    r2 = _run(tmp_path, "json_transform", request)
    expected = {"scaled": [3, 6, -12], "sum": -3, "count": 3, "scale": 3}
    assert r1["result"] == expected and r2["result"] == expected
    assert r1["input_digest"] == r2["input_digest"] == digest(request)
    assert r1["result_digest"] == r2["result_digest"] == digest(expected)
    assert r1["plugin"]["plugin_sha256"] == r2["plugin"]["plugin_sha256"]
    assert r1["run_id"] != r2["run_id"] and r1["record_digest"] != r2["record_digest"]
    assert r1["outputs"] == [] and r1["collected"] == []
    audit = psbx.verify_audit_log(tmp_path)
    assert audit["ok"] is True and audit["count"] == 2
    raw = (tmp_path / "plugin-sandbox" / "audit.jsonl").read_bytes()
    assert raw.endswith(NL) and b"\r\n" not in raw
    lines = [json.loads(item) for item in raw.decode("utf-8").splitlines()]
    assert [line["seq"] for line in lines] == [1, 2]
    assert lines[1]["prev_digest"] == lines[0]["entry_digest"]
    assert lines[1]["entry_digest"] == audit["tail_digest"]
    assert lines[0]["run_digest"] == r1["record_digest"] and lines[1]["run_digest"] == r2["record_digest"]
    assert lines[0]["result_digest"] == r1["result_digest"] and lines[1]["result_digest"] == r2["result_digest"]


def test_output_writer_reads_input_and_only_output_writable(tmp_path):
    request = {"title": "demo", "lines": ["a", "b"], "n": 2}
    out_dir = tmp_path / "collected"
    rec = _run(tmp_path, "output_writer", request, collect_to=out_dir)
    assert rec["status"] == "ok", rec["error"]
    assert rec["result"] == {"wrote": ["output/sub/report.txt", "output/data.json"], "mirror": request}
    assert [o["path"] for o in rec["outputs"]] == ["output/data.json", "output/sub/report.txt"]
    assert (out_dir / "data.json").read_text(encoding="utf-8") == canonical_bytes(request).decode("utf-8")
    assert (out_dir / "sub" / "report.txt").read_text(encoding="utf-8") == "title=demo\nlines=2\n"
    assert rec["collected"] == ["output/data.json", "output/sub/report.txt"]
    assert rec["denied_total"] == 0 and _denials(rec) == []
    assert any(e["action"] == "allow_write" and e["event"] == "open" for e in rec["audit_events"])
    # 同目录 helper 可 import（word_count）与 input 只读读取已验证
    assert psbx.verify_record(rec)["ok"] is True


def test_child_env_cwd_and_sys_path_are_restricted(tmp_path):
    rec = _run(tmp_path, "env_probe", {})
    assert rec["status"] == "ok", rec["error"]
    info = rec["result"]
    env = info["env"]
    assert set(env) <= {"PATH", "HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR", "SYSTEMROOT", "WINDIR", "LANG"}
    for forbidden in ("PYTHONPATH", "PYTHONHOME", "DSH_HOME", "DSH_SESSION_ID", "USERNAME", "APPDATA"):
        assert forbidden not in env
    assert "plugin-sandbox-" in env["HOME"] and "plugin-sandbox-" in env["TEMP"]
    assert "nfenz" not in env["PATH"].lower() and "ninfenz" not in env["PATH"].lower()
    assert info["flags"] == {"isolated": 1, "no_site": 1, "no_bytecode": 1, "utf8": 1}
    repo = str(REPO.resolve()).lower()
    cwd = str(Path(info["cwd"]).resolve()).lower()
    assert not cwd.startswith(repo) and "nf-plugin-sandbox-" in cwd
    assert "plugin-sandbox-" in cwd
    sys_paths = [str(Path(p).resolve()).lower() for p in info["sys_path"]]
    assert sys_paths, info["sys_path"]
    for entry in sys_paths:
        assert not entry.startswith(repo), entry
    assert str(CLI_DIR.resolve()).lower() not in sys_paths
    assert not any("ninfenz" in entry for entry in sys_paths)


# --------------------------------------------------------------------------- manifest 矩阵
@pytest.mark.parametrize("case", [
    "missing_manifest", "missing_entry_field", "unknown_field", "wrong_schema", "bad_id", "bad_version",
    "entry_traversal", "entry_absolute", "entry_not_py", "entry_missing", "entry_subdir_traversal",
    "duplicate_keys", "non_object", "bom_manifest",
])
def test_invalid_manifest_rejected_without_spawn(tmp_path, case):
    root = tmp_path / "root"
    folder = tmp_path / "plug"
    folder.mkdir()
    text = 'def run(request):\n    return {"ok": 1}\n'
    (folder / "plugin.py").write_text(text, encoding="utf-8", newline="\n")
    raw = None
    doc = _manifest()
    if case == "missing_manifest":
        doc = None
    elif case == "missing_entry_field":
        doc = _manifest(); doc.pop("entry")
    elif case == "unknown_field":
        doc = _manifest(); doc["permissions"] = ["network"]
    elif case == "wrong_schema":
        doc = _manifest(schema="nf-plugin-manifest/1")
    elif case == "bad_id":
        doc = _manifest(id="Bad ID")
    elif case == "bad_version":
        doc = _manifest(version="1.0")
    elif case == "entry_traversal":
        doc = _manifest(entry="../evil.py")
    elif case == "entry_absolute":
        doc = _manifest(entry="/abs/plugin.py")
    elif case == "entry_not_py":
        doc = _manifest(entry="plugin.txt")
    elif case == "entry_missing":
        doc = _manifest(entry="missing.py")
    elif case == "entry_subdir_traversal":
        doc = _manifest(entry="sub/../../plugin.py")
    elif case == "duplicate_keys":
        raw = ('{"schema":"nf-plugin-sandbox-manifest/1","id":"a","id":"b","version":"1.0.0",'
               '"entry":"plugin.py"}')
    elif case == "non_object":
        raw = "[]"
    elif case == "bom_manifest":
        raw = "\ufeff" + json.dumps(_manifest())
    if raw is not None:
        (folder / "manifest.json").write_text(raw, encoding="utf-8", newline="\n")
    elif doc is not None:
        (folder / "manifest.json").write_text(json.dumps(doc), encoding="utf-8", newline="\n")
    if case == "entry_not_py":
        (folder / "plugin.txt").write_text(text, encoding="utf-8", newline="\n")
    rec = psbx.run_plugin(folder, {}, consent=True, root=root)
    assert rec["status"] == "invalid_manifest" and rec["ok"] is False, (case, rec["status"], rec["error"])
    assert rec["error"]["code"] == "invalid_manifest"
    assert rec["plugin"] is None and rec["result"] is None and rec["sandbox"]["spawned"] is False
    assert rec["sandbox"]["child_pid"] is None
    assert psbx.verify_record(rec)["ok"] is True
    audit = psbx.verify_audit_log(root)
    assert audit["ok"] is True and audit["count"] == 1
    line = json.loads((root / "plugin-sandbox" / "audit.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert line["status"] == "invalid_manifest" and line["plugin_sha"] is None and line["error_code"] == "invalid_manifest"


def test_plugin_dir_symlink_is_rejected(tmp_path):
    folder = _mk_plugin(tmp_path, _manifest(), name="symlink_case")
    target = tmp_path / "outside.txt"
    target.write_text("outside-secret", encoding="utf-8")
    try:
        os.symlink(target, folder / "linked.txt")
    except (OSError, NotImplementedError):
        pytest.skip("当前环境不允许创建符号链接")
    rec = psbx.run_plugin(folder, {}, consent=True, root=tmp_path / "root")
    assert rec["status"] == "invalid_manifest" and rec["ok"] is False
    assert "符号链接" in rec["error"]["message"]
    assert rec["sandbox"]["spawned"] is False
    assert "outside-secret" not in json.dumps(rec, ensure_ascii=False)


# --------------------------------------------------------------------------- 恶意矩阵（拒绝类）
def _matrix_request(name, tmp_path):
    if name == "read_host":
        target = tmp_path / "host-secret.txt"
        target.write_text("HOST-SECRET-SENTINEL", encoding="utf-8", newline="\n")
        return {"path": str(target)}
    if name == "list_host":
        folder = tmp_path / "host-dir"
        folder.mkdir()
        (folder / "inner.txt").write_text("x", encoding="utf-8", newline="\n")
        return {"path": str(folder)}
    if name == "write_host":
        return {"path": str(tmp_path / "host-write-target.txt")}
    if name == "remove_host":
        target = tmp_path / "host-keep.txt"
        target.write_text("keep", encoding="utf-8", newline="\n")
        return {"path": str(target)}
    if name == "import_workspace":
        return {"path": str(REPO / "app" / "cli")}
    return {}


def _event_matches(name, event):
    ev, target = event["event"], event["target"]
    if name == "net_socket":
        return ev.startswith("socket.") or ev == "urllib.Request"
    if name == "net_urllib":
        return ev in ("urllib.Request", "urllib.urlopen") or ev.startswith(("socket.", "http.client.")) \
            or (ev == "import" and target == "winreg")
    if name == "subprocess_run":
        return ev == "subprocess.Popen" or (ev == "import" and target in ("_winapi", "subprocess"))
    if name == "os_system":
        return ev == "os.system"
    if name == "os_exec":
        return ev.startswith("os.exec")
    if name == "ctypes_call":
        return ev.startswith("ctypes.") or (ev == "import" and target in ("ctypes", "_ctypes"))
    if name in ("read_host", "write_host", "write_escape", "write_plugin_dir"):
        return ev == "open" and event["reason"] in ("read_outside_sandbox", "write_outside_output")
    if name == "list_host":
        return ev in ("os.listdir", "os.scandir") and event["reason"] == "list_outside_sandbox"
    if name == "remove_host":
        return ev == "os.remove" and event["reason"] == "modify_outside_output"
    if name == "import_workspace":
        return event["reason"] in ("list_outside_sandbox", "read_outside_sandbox")
    if name == "caught_violation":
        return ev.startswith("socket.")
    raise AssertionError("unknown matrix case " + name)


@pytest.mark.parametrize("name", [
    "net_socket", "net_urllib", "subprocess_run", "os_system", "os_exec", "ctypes_call",
    "read_host", "list_host", "write_host", "write_escape", "write_plugin_dir", "remove_host",
    "import_workspace", "caught_violation",
])
def test_malicious_matrix_denied_by_audit_hook(tmp_path, name):
    request = _matrix_request(name, tmp_path)
    rec = _run(tmp_path, name, request)
    assert rec["status"] == "denied" and rec["ok"] is False, (name, rec["status"], rec["error"])
    assert rec["error"]["code"] == "audit_denied"
    assert rec["result"] is None and rec["result_digest"] is None
    assert rec["outputs"] == [] and rec["collected"] == []
    assert rec["denied_total"] >= 1
    denials = _denials(rec)
    assert denials, (name, rec["audit_events"])
    assert any(_event_matches(name, event) for event in denials), (name, denials)
    assert psbx.verify_record(rec)["ok"] is True
    # 宿主文件/目录未被改写、未泄露
    if name == "read_host":
        assert "HOST-SECRET-SENTINEL" not in json.dumps(rec, ensure_ascii=False)
        assert (tmp_path / "host-secret.txt").read_text(encoding="utf-8") == "HOST-SECRET-SENTINEL"
    if name == "list_host":
        assert "inner.txt" not in json.dumps(rec, ensure_ascii=False)
    if name in ("write_host", "write_escape"):
        assert not (tmp_path / "host-write-target.txt").exists()
        assert not (tmp_path / "escape.txt").exists()
    if name == "remove_host":
        assert (tmp_path / "host-keep.txt").read_text(encoding="utf-8") == "keep"
    # 被拒的运行也进入链式审计
    audit = psbx.verify_audit_log(tmp_path)
    assert audit["ok"] is True and audit["count"] == 1
    line = json.loads((tmp_path / "plugin-sandbox" / "audit.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert line["status"] == "denied" and line["error_code"] == "audit_denied" and line["ok"] is False
    assert line["result_digest"] is None and line["denied_total"] >= 1
    assert len(line["plugin_sha"]) == 64


# --------------------------------------------------------------------------- 超时 / 崩溃 / 异常 / 上限
def test_infinite_loop_times_out_and_kills_process_tree(tmp_path):
    started = time.monotonic()
    rec = _run(tmp_path, "infinite_loop", {}, timeout_ms=300)
    elapsed = time.monotonic() - started
    assert rec["status"] == "timeout" and rec["ok"] is False
    assert rec["error"]["code"] == "timeout" and rec["error"]["phase"] == "run"
    assert rec["result"] is None and rec["result_digest"] is None
    pid = rec["sandbox"]["child_pid"]
    assert isinstance(pid, int) and pid > 0 and rec["sandbox"]["spawned"] is True
    assert rec["duration_ms"] >= 250 and elapsed < 15
    assert _pid_alive(pid) is False
    assert psbx.verify_record(rec)["ok"] is True and psbx.verify_audit_log(tmp_path)["ok"] is True


def test_os_exit_without_envelope_is_crashed(tmp_path):
    rec = _run(tmp_path, "exit_hard", {})
    assert rec["status"] == "crashed" and rec["ok"] is False
    assert rec["error"]["code"] == "plugin_crashed"
    assert rec["error"]["exit_code"] == 7
    assert rec["result"] is None and rec["result_digest"] is None
    assert rec["sandbox"]["spawned"] is True
    assert psbx.verify_record(rec)["ok"] is True


def test_plugin_exception_and_contract_error_map_to_error(tmp_path):
    rec = _run(tmp_path, "raise_error", {})
    assert rec["status"] == "error" and rec["error"]["code"] == "plugin_exception"
    assert rec["error"]["type"] == "ValueError" and "boom from plugin" in rec["error"]["message"]
    assert rec["error"]["phase"] == "run" and rec["result"] is None and rec["result_digest"] is None
    rec2 = _run(tmp_path, "syntax_error", {})
    assert rec2["status"] == "error" and rec2["error"]["type"] == "SyntaxError" and rec2["error"]["phase"] == "import"
    rec3 = _run(tmp_path, "no_run", {})
    assert rec3["status"] == "error" and "run(request)" in rec3["error"]["message"]
    rec4 = _run(tmp_path, "word_count", {"text": 123})
    assert rec4["status"] == "error" and rec4["error"]["type"] == "TypeError"
    for item in (rec, rec2, rec3, rec4):
        assert psbx.verify_record(item)["ok"] is True
    assert psbx.verify_audit_log(tmp_path)["ok"] is True and psbx.verify_audit_log(tmp_path)["count"] == 4


def test_big_stdout_and_stderr_are_capped_by_parent(tmp_path):
    rec = _run(tmp_path, "big_stdout", {}, max_stdout_bytes=1024)
    assert rec["status"] == "stdout_limit" and rec["error"]["code"] == "stdout_limit"
    assert rec["stdout"]["truncated"] is True and rec["stdout"]["bytes"] > 1024
    assert len(rec["stdout"]["preview"]) <= 512 and rec["result"] is None
    assert not _pid_alive(rec["sandbox"]["child_pid"])
    rec_fd = _run(tmp_path, "big_stdout_fd", {}, max_stdout_bytes=1024)
    assert rec_fd["status"] == "stdout_limit" and rec_fd["stdout"]["truncated"] is True
    assert rec_fd["stdout"]["bytes"] > 1024 and rec_fd["result"] is None
    assert not _pid_alive(rec_fd["sandbox"]["child_pid"])
    rec_err = _run(tmp_path, "big_stderr", {}, max_stderr_bytes=1024)
    assert rec_err["status"] == "stderr_limit" and rec_err["error"]["code"] == "stderr_limit"
    assert rec_err["stderr"]["truncated"] is True and rec_err["stderr"]["bytes"] > 1024
    assert rec_err["result"] is None
    assert psbx.verify_audit_log(tmp_path)["ok"] is True


def test_big_output_file_big_result_and_non_canonical_values(tmp_path):
    rec = _run(tmp_path, "big_output", {}, max_output_bytes=512)
    assert rec["status"] == "output_limit" and rec["error"]["code"] == "output_limit"
    assert rec["outputs"] == [] and rec["result"] is None and rec["result_digest"] is None
    rec2 = _run(tmp_path, "big_result", {}, max_result_bytes=256)
    assert rec2["status"] == "result_limit" and rec2["error"]["code"] == "result_limit"
    assert rec2["result"] is None and rec2["result_digest"] is None
    assert len(canonical_bytes(rec2)) < 8192
    rec3 = _run(tmp_path, "float_result", {})
    assert rec3["status"] == "invalid_result" and rec3["error"]["code"] == "invalid_result"
    assert "浮点" in rec3["error"]["message"]
    assert rec3["result"] is None and rec3["result_digest"] is None
    for item in (rec, rec2, rec3):
        assert psbx.verify_record(item)["ok"] is True
    assert psbx.verify_audit_log(tmp_path)["ok"] is True


def test_non_canonical_request_and_bad_limits(tmp_path):
    rec = _run(tmp_path, "word_count", {"bad": 1.5})
    assert rec["status"] == "invalid_request" and rec["error"]["code"] == "invalid_request"
    assert rec["sandbox"]["spawned"] is False and rec["input_digest"] is None and rec["plugin"] is None
    assert psbx.verify_audit_log(tmp_path)["ok"] is True
    with pytest.raises(psbx.SandboxError):
        psbx.run_plugin(FX / "word_count", {}, consent=True, root=tmp_path, timeout_ms=0)
    with pytest.raises(psbx.SandboxError):
        psbx.run_plugin(FX / "word_count", {}, consent=True, root=tmp_path, timeout_ms=True)
    with pytest.raises(psbx.SandboxError):
        psbx.run_plugin(FX / "word_count", {}, consent=True, root=tmp_path, max_stdout_bytes=10 ** 12)
    assert psbx.verify_audit_log(tmp_path)["count"] == 1


# --------------------------------------------------------------------------- 篡改 fail-closed
def test_audit_chain_tamper_and_record_verify_fail_closed(tmp_path):
    r1 = _run(tmp_path, "word_count", {"text": "one two"})
    r2 = _run(tmp_path, "json_transform", {"values": [1], "scale": 2})
    assert psbx.verify_audit_log(tmp_path)["ok"] is True
    audit_file = tmp_path / "plugin-sandbox" / "audit.jsonl"
    lines = audit_file.read_bytes().split(b"\n")
    entry = json.loads(lines[0])
    entry["status"] = "error"
    entry.pop("entry_digest")
    entry["entry_digest"] = digest(entry)
    lines[0] = canonical_bytes(entry)
    audit_file.write_bytes(b"\n".join(lines))
    broken = psbx.verify_audit_log(tmp_path)
    assert broken["ok"] is False and broken["issues"], broken
    assert any("prev_digest" in issue or "entry_digest" in issue or "status" in issue for issue in broken["issues"])
    with pytest.raises(psbx.SandboxError):
        _run(tmp_path, "word_count", {"text": "after-tamper"})
    tampered = json.loads(json.dumps(r1))
    tampered["result"]["words"] = 999
    rep = psbx.verify_record(tampered)
    assert rep["ok"] is False and any("record_digest" in issue for issue in rep["issues"])
    assert psbx.verify_record(r1)["ok"] is True and psbx.verify_record(r2)["ok"] is True
    tampered2 = json.loads(json.dumps(r1))
    tampered2["result_digest"] = digest({"words": 999})
    tampered2.pop("record_digest")
    tampered2["record_digest"] = digest(tampered2)
    rep2 = psbx.verify_record(tampered2)
    assert rep2["ok"] is False and any("result_digest" in issue for issue in rep2["issues"])
    assert psbx.verify_audit_log(tmp_path / "missing-root") == {
        "schema": "nf-plugin-sandbox-audit-verify/1", "ok": True, "exists": False, "count": 0,
        "issues": [], "tail_digest": "0" * 64, "log": "plugin-sandbox/audit.jsonl"}


# --------------------------------------------------------------------------- 独立 CLI 入口
def test_standalone_cli_entry_and_not_registered(tmp_path):
    root = tmp_path / "root"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(CLI_DIR)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    def cli(*args, module="nf_app.plugin_sandbox"):
        return subprocess.run([sys.executable, "-m", module, *args], cwd=str(tmp_path), env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=120)

    p = cli("run", "--plugin", str(FX / "word_count"), "--request", json.dumps({"text": "hello world"}),
            "--consent", "--root", str(root), "--json")
    assert p.returncode == 0, (p.stdout, p.stderr)
    lines = p.stdout.strip().splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["status"] == "ok" and rec["result"]["words"] == 2 and rec["result"]["chars"] == 11
    assert lines[0].encode("utf-8") == canonical_bytes(rec)
    p2 = cli("run", "--plugin", str(FX / "word_count"), "--request", '{"text":"x"}', "--root", str(root), "--json")
    assert p2.returncode == 3
    rec2 = json.loads(p2.stdout.strip())
    assert rec2["status"] == "denied" and rec2["error"]["code"] == "consent_required"
    p3 = cli("verify-audit", "--root", str(root), "--json")
    assert p3.returncode == 0
    report = json.loads(p3.stdout.strip())
    assert report["ok"] is True and report["count"] == 2
    rec_file = tmp_path / "record.json"
    rec_file.write_text(lines[0], encoding="utf-8", newline="\n")
    p4 = cli("verify-record", "--record", str(rec_file), "--json", module="nf_app.commands.plugin_sandbox_cmd")
    assert p4.returncode == 0 and json.loads(p4.stdout.strip())["ok"] is True
    # 人类可读模式与超时退出码 3
    p5 = cli("run", "--plugin", str(FX / "infinite_loop"), "--request", "{}", "--consent", "--root", str(root),
             "--timeout-ms", "200")
    assert p5.returncode == 3, (p5.stdout, p5.stderr)
    assert "status=timeout" in p5.stdout
    # 未接入 nf 子命令注册表（独立入口，不出现 plugin-sandbox 子命令）
    help_proc = subprocess.run([sys.executable, "-m", "nf_app", "--help"], cwd=str(REPO), env=env,
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert help_proc.returncode == 0
    assert "plugin-sandbox" not in help_proc.stdout
