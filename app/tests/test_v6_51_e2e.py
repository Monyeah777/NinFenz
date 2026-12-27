"""V6-51 本地模型接入（nf-local-provider/1 · nf-local-check/1 · nf-local-run/1 · nf-local-run-list/1 · nf-local-run-verify/1）S1–S5 e2e。

覆盖 14 道：
1 schema/远端 URL 拒绝/密钥字段拒绝/registry；2 配置保存/摘要/show/list/关联能力卡；
3 command check 成功；4 缺命令/超时/非零/空输出 fail-closed；5 本地 Ollama unavailable(model_not_pulled)+fake localhost server；
6 断网 env + 本地 stub 跑通槽位任务、精确 context_text/digest 传播、usage/network/run_digest/幂等/show/verify/list；
7 output schema/constraints/acceptance/constraint_pack 失败零写不入稿；8 执行失败/任务-上下文不匹配/缺命令/不写 acceptance；
9 权限/consent 矩阵 + 无密钥泄漏；10 CLI parity + 人类可读输出；11 MCP/registry/Studio 静态；
12 篡改/被改 provider/run 与恢复；13 性能/超时；14 既有 V6-45/48/49/50 回归。

运行：python -X utf8 -m pytest app/tests/test_v6_51_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures"
LFIX = FIX / "local-model"
STUB = LFIX / "stub_provider.py"
REFS = json.loads((LFIX / "refs.json").read_text(encoding="utf-8"))
TASK_ID = "st_2f5378da73d459a1"
TASK_DIGEST = "2f5378da73d459a1b2f7c2405e48d11a0f572270f1d2d52af410f549c39030bf"
AT = "2026-12-18T04:20:00+08:00"
AT2 = "2026-12-18T04:21:00+08:00"
AT3 = "2026-12-18T04:22:00+08:00"
DEAD_PROXY = "http://127.0.0.1:9"

LM_SCHEMAS = [
    "nf-local-provider", "nf-local-provider-list", "nf-local-check",
    "nf-local-run", "nf-local-run-list", "nf-local-run-verify",
]
LM_OPS = [
    "local-provider-save", "local-provider-show", "local-provider-list",
    "local-model-check", "local-model-run", "local-model-show", "local-model-list", "local-model-verify",
]
WRITE_OPS = ["local-provider-save", "local-model-run"]
READ_OPS = [o for o in LM_OPS if o not in WRITE_OPS]
VALID_RUN_OUTPUT = {"text": "本地模型验收通过 [inputs/brief.md] ctx=deadbeef"}


# ---------------------------------------------------------------- helpers

def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[(list(e.absolute_path), e.message) for e in errs][:5]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _call_env(core: Path, op: str, req: dict, env: dict | None = None) -> dict:
    import os
    environ = os.environ.copy()
    if env:
        environ.update(env)
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, check=False, env=environ)
    return json.loads(p.stdout.decode("utf-8"))


def _call(core: Path, op: str, req: dict) -> dict:
    return _call_env(core, op, req)


def _ok(core: Path, op: str, req: dict, env: dict | None = None) -> dict:
    envl = _call_env(core, op, req, env)
    assert envl["exit"] == 0 and envl["ok"] is True, (op, envl.get("error"), str(envl.get("result"))[:500])
    return envl["result"]


def _err(core: Path, op: str, req: dict, env: dict | None = None) -> dict:
    envl = _call_env(core, op, req, env)
    assert envl["exit"] != 0 and envl["ok"] is False and isinstance(envl.get("error"), dict), (op, envl)
    assert envl["error"].get("code") and envl["error"].get("message") and envl["error"].get("fix"), (op, envl["error"])
    return envl


def _fresh_root(tmp_path: Path, name: str = "root") -> Path:
    root = tmp_path / name
    shutil.copytree(LFIX / "root", root)
    return root


def _cfg(pid: str = "local_stub", mode: str = "ok", **over) -> dict:
    cfg = {
        "schema": "nf-local-provider/1", "id": pid, "name": "本地 stub（fixture）", "mode": "command",
        "command": "python", "args": [str(STUB), "--mode", mode], "model": "fixture-stub",
        "timeout_ms": 5000, "env_allowlist": [], "network_policy": "local_only",
        "provider_card_id": "local_fixture",
    }
    cfg.update(over)
    return cfg


def _save(core: Path, root: Path, cfg: dict, confirm: bool = True, reason: str = "v6-51 test", at: str = AT) -> dict:
    return _ok(core, "local-provider-save", {"root": str(root), "config": cfg, "confirm": confirm, "reason": reason, "by": "tester", "at": at})


def _assemble(core: Path, root: Path, call_id: str = "call_v651", task_id: str = TASK_ID, at: str = AT, budget: int = 6000) -> dict:
    return _ok(core, "context-assemble", {"root": str(root), "call_id": call_id, "task_id": task_id, "refs": REFS, "token_budget": budget, "at": at, "by": "tester"})


def _run(core: Path, root: Path, pid: str = "local_stub", call_id: str = "call_v651", at: str = AT3, env: dict | None = None, **over) -> dict:
    req = {"root": str(root), "provider_id": pid, "task_id": over.pop("task_id", TASK_ID), "call_id": call_id, "confirm": True, "reason": "v6-51 test run", "by": "tester", "at": at}
    req.update(over)
    return _ok(core, "local-model-run", req, env)


def _unused_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class _FakeOllama:
    """本地 localhost fake Ollama HTTP 服务：只绑 127.0.0.1 随机端口；记录收到的请求；不发任何外部请求。"""

    def __init__(self, models):
        self.models = list(models)
        self.records: list[dict] = []
        owner = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # noqa: A003
                pass

            def _send(self, status, obj):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802
                owner.records.append({"method": "GET", "path": self.path})
                if self.path == "/api/tags":
                    self._send(200, {"models": [{"name": m} for m in owner.models]})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(n)
                try:
                    body = json.loads(raw.decode("utf-8"))
                except Exception:
                    body = {}
                owner.records.append({"method": "POST", "path": self.path, "body": body, "raw": raw.decode("utf-8", errors="replace")})
                if self.path == "/api/chat":
                    out = {"text": "本地模型验收通过 [inputs/brief.md] fake-ollama"}
                    self._send(200, {"model": body.get("model"), "done": True, "message": {"role": "assistant", "content": json.dumps(out, ensure_ascii=False)}, "prompt_eval_count": 12, "eval_count": 7})
                else:
                    self._send(404, {"error": "not found"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class _ProxyCanary:
    """本地 TCP canary：如果核心或 stub 从 HTTP(S)_PROXY 发出任何外发连接就会计数 >0。"""

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.connections = 0
        self._stop = False
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self):
        while not self._stop:
            try:
                c, _ = self.sock.accept()
                self.connections += 1
                c.close()
            except socket.timeout:
                continue
            except OSError:
                break

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self._stop = True
        try:
            self.sock.close()
        except OSError:
            pass
        self.thread.join(timeout=5)


# ---------------------------------------------------------------- 1. schema / remote / secret reject / registry

def test_01_schema_rejects_remote_url_secret_fields_and_registry(core: Path, tmp_path: Path):
    for stem in LM_SCHEMAS:
        jsonschema.Draft202012Validator.check_schema(_schema(stem))
    # valid fixtures pass, invalid fixtures rejected
    vdir = FIX / "schema" / "valid"
    for stem in LM_SCHEMAS:
        docs = sorted((vdir / stem).glob("*.json"))
        assert docs, stem
        for d in docs:
            _js(stem, json.loads(d.read_text(encoding="utf-8")))
        invs = sorted((FIX / "schema" / "invalid" / stem).glob("*.json"))
        assert len(invs) >= 2, stem
        for d in invs:
            errs = list(jsonschema.Draft202012Validator(_schema(stem)).iter_errors(json.loads(d.read_text(encoding="utf-8"))))
            assert errs, f"{stem}/{d.name} 应被 schema 拒绝"
    # schema itself rejects remote endpoint (ollama_http) and endpoint in command mode
    good = _cfg("schema_probe")
    good.pop("provider_card_id")
    _js("nf-local-provider", {**good, "provider_card_id": "local_fixture", "config_digest": "0" * 64})
    remote = {"schema": "nf-local-provider/1", "id": "remote_one", "name": "x", "mode": "ollama_http", "endpoint": "http://example.com:11434", "model": "m", "timeout_ms": 1000, "env_allowlist": [], "network_policy": "local_only"}
    assert list(jsonschema.Draft202012Validator(_schema("nf-local-provider")).iter_errors(remote))
    assert list(jsonschema.Draft202012Validator(_schema("nf-local-provider")).iter_errors({**good, "provider_card_id": "local_fixture", "config_digest": "0" * 64, "endpoint": "http://127.0.0.1:11434"}))
    # core rejects remote URL / secrets / policy / unknown / mismatched mode fields -> NF-LMP-002 zero write
    root = _fresh_root(tmp_path)
    before = sorted((root / "local-providers").glob("*")) if (root / "local-providers").exists() else []
    bads = [
        {**_cfg("bad_remote"), "mode": "ollama_http", "endpoint": "http://example.com:11434", "command": None, "args": None},
        {**_cfg("bad_http_arg"), "args": [str(STUB), "--url", "https://example.com/x"]},
        {**_cfg("bad_secret"), "api_key": "sk-nope"},
        {**_cfg("bad_token"), "auth_token": "t"},
        {**_cfg("bad_env"), "env_allowlist": ["OPENAI_API_KEY"]},
        {**_cfg("bad_policy"), "network_policy": "online"},
        {**_cfg("bad_unknown"), "gpu": True},
        {**_cfg("bad_cmd_endpoint"), "endpoint": "http://127.0.0.1:11434"},
        {**_cfg("bad_cmd_missing"), "command": None},
        {**_cfg("bad_ollama_cmd"), "mode": "ollama_http", "endpoint": "http://127.0.0.1:11434"},
    ]
    for cfg in bads:
        cfg = {k: v for k, v in cfg.items() if v is not None}
        e = _err(core, "local-provider-save", {"root": str(root), "config": cfg, "confirm": True, "reason": "bad cfg"})
        assert e["error"]["code"] == "NF-LMP-002", (cfg.get("id"), e["error"])
        assert e["error"]["message"] and e["error"]["fix"]
    after = sorted((root / "local-providers").glob("*")) if (root / "local-providers").exists() else []
    assert after == before
    # registry: 8 ops, read free, write edit+consent, protocol capability mapping
    reg = _ok(core, "capability-registry", {})
    by = {e["name"]: e for e in reg["entries"]}
    for op in LM_OPS:
        assert op in by, op
    for op in WRITE_OPS:
        assert by[op]["consent_required"] is True and by[op]["capability"] == "edit" and by[op]["side_effect"] == "fs_write", op
        assert by[op]["annotations"]["readOnlyHint"] is False
    for op in READ_OPS:
        assert by[op]["consent_required"] is False and by[op]["capability"] is None and by[op]["side_effect"] == "none", op
        assert by[op]["annotations"]["readOnlyHint"] is True
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))
    def find_map(o):
        if isinstance(o, dict):
            if "provider-card-save" in o:
                return o
            for v in o.values():
                r = find_map(v)
                if r is not None:
                    return r
        return None
    cm = find_map(caps)
    assert cm["local-provider-save"] == "edit" and cm["local-model-run"] == "edit"
    assert "local-model-check" not in cm


# ---------------------------------------------------------------- 2. config save/show/list/digest/card link

def test_02_config_save_show_list_digest_and_card_link(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    cfg = _cfg("local_stub")
    saved = _save(core, root, cfg)
    _js("nf-local-provider", saved)
    assert saved["id"] == "local_stub" and saved["config_digest"] == _digest({k: v for k, v in saved.items() if k != "config_digest"})
    assert saved["network_policy"] == "local_only" and saved["env_allowlist"] == []
    assert saved["args"] == [str(STUB), "--mode", "ok"]
    p = root / "local-providers" / "local_stub.json"
    assert p.is_file()
    assert json.loads(p.read_text(encoding="utf-8")) == saved
    # show/list same
    assert _ok(core, "local-provider-show", {"root": str(root), "provider_id": "local_stub"}) == saved
    lst = _ok(core, "local-provider-list", {"root": str(root)})
    _js("nf-local-provider-list", lst)
    assert lst["count"] == 1 and lst["invalid"] == [] and lst["providers"] == [saved]
    assert lst["list_digest"] == _digest({"providers": lst["providers"], "invalid": lst["invalid"]})
    # overwrite same id new config -> new digest
    cfg2 = _cfg("local_stub", model="fixture-stub-v2", timeout_ms=6000)
    saved2 = _save(core, root, cfg2, at=AT2)
    assert saved2["config_digest"] != saved["config_digest"] and saved2["model"] == "fixture-stub-v2"
    assert _ok(core, "local-provider-show", {"root": str(root), "provider_id": "local_stub"}) == saved2
    # missing provider -> NF-LMP-004
    e = _err(core, "local-provider-show", {"root": str(root), "provider_id": "not_there"})
    assert e["error"]["code"] == "NF-LMP-004"
    # missing linked card -> NF-LMP-046 zero write
    e = _err(core, "local-provider-save", {"root": str(root), "config": _cfg("with_missing_card", provider_card_id="no_such_card"), "confirm": True, "reason": "x"})
    assert e["error"]["code"] == "NF-LMP-046"
    assert not (root / "local-providers" / "with_missing_card.json").exists()
    # linked card kind/offline constraint
    online = {**_cfg("with_online_card"), "provider_card_id": "online_cheap"}
    e = _err(core, "local-provider-save", {"root": str(root), "config": online, "confirm": True, "reason": "x"})
    assert e["error"]["code"] == "NF-LMP-046"
    # save with declared wrong digest -> NF-LMP-002 zero write
    wrong = {**_cfg("wrong_digest"), "config_digest": "f" * 64}
    e = _err(core, "local-provider-save", {"root": str(root), "config": wrong, "confirm": True, "reason": "x"})
    assert e["error"]["code"] == "NF-LMP-002"
    assert not (root / "local-providers" / "wrong_digest.json").exists()


# ---------------------------------------------------------------- 3. command check success + fail modes

def test_03_check_command_success_missing_timeout_nonzero_empty(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    _save(core, root, _cfg("local_stub"))
    chk = _ok(core, "local-model-check", {"root": str(root), "provider_id": "local_stub", "at": AT})
    _js("nf-local-check", chk)
    assert chk["ok"] is True and chk["status"] == "available" and chk["transport"] == "command_stdio"
    assert chk["version"] == "nf-local-stub 1.0.0" and chk["latency_ms"] >= 0
    assert chk["config_digest"] == _ok(core, "local-provider-show", {"root": str(root), "provider_id": "local_stub"})["config_digest"]
    assert chk["provider_card_id"] == "local_fixture" and len(chk["provider_card_digest"]) == 64
    assert chk["check_digest"] == _digest({k: v for k, v in chk.items() if k != "check_digest"})
    assert chk["checked_at"] == AT
    # missing command -> NF-LMP-020 reason=command_not_found
    _save(core, root, _cfg("p_missing", command=str(tmp_path / "no-such-dir" / "nope.exe"), args=[], provider_card_id=None))
    e = _err(core, "local-model-check", {"root": str(root), "provider_id": "p_missing"})
    assert e["error"]["code"] == "NF-LMP-020"
    assert "reason=command_not_found" in e["error"]["message"] and e["error"]["fix"]
    # missing bare command in PATH -> 020
    _save(core, root, _cfg("p_missing_path", command="definitely-no-such-local-command-v651", args=[], provider_card_id=None))
    e = _err(core, "local-model-check", {"root": str(root), "provider_id": "p_missing_path"})
    assert e["error"]["code"] == "NF-LMP-020" and "reason=command_not_found" in e["error"]["message"]
    # timeout -> NF-LMP-021
    _save(core, root, _cfg("p_check_sleep", mode="check_sleep", timeout_ms=250))
    t0 = time.perf_counter()
    e = _err(core, "local-model-check", {"root": str(root), "provider_id": "p_check_sleep"})
    dt = time.perf_counter() - t0
    assert e["error"]["code"] == "NF-LMP-021" and "reason=timeout" in e["error"]["message"]
    assert dt < 4.0, f"timeout 未及时终止：{dt:.2f}s"
    # nonzero -> NF-LMP-022
    _save(core, root, _cfg("p_check_nonzero", mode="check_nonzero"))
    e = _err(core, "local-model-check", {"root": str(root), "provider_id": "p_check_nonzero"})
    assert e["error"]["code"] == "NF-LMP-022" and "reason=nonzero" in e["error"]["message"]
    # empty output -> NF-LMP-023
    _save(core, root, _cfg("p_check_empty", mode="check_empty"))
    e = _err(core, "local-model-check", {"root": str(root), "provider_id": "p_check_empty"})
    assert e["error"]["code"] == "NF-LMP-023" and "reason=empty_response" in e["error"]["message"]
    # check never writes runs / acceptances
    assert not (root / "local-runs").exists() and not (root / "slot-task-acceptances").exists()


# ---------------------------------------------------------------- 4. Ollama unavailable + fake localhost server

def test_04_ollama_unavailable_and_fake_localhost_adapter(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    port = _unused_port()
    ep = f"http://127.0.0.1:{port}"
    cfg = {"schema": "nf-local-provider/1", "id": "ollama_local", "name": "本地 Ollama", "mode": "ollama_http", "endpoint": ep, "model": "qwen-test:latest", "timeout_ms": 5000, "env_allowlist": [], "network_policy": "local_only"}
    saved = _save(core, root, cfg)
    _js("nf-local-provider", saved)
    assert saved["endpoint"] == ep and "command" not in saved and "args" not in saved
    # no service -> unavailable reason + fix
    e = _err(core, "local-model-check", {"root": str(root), "provider_id": "ollama_local"})
    assert e["error"]["code"] == "NF-LMP-024"
    assert "unavailable" in e["error"]["message"] and "ollama_unavailable" in e["error"]["message"]
    assert "ollama" in e["error"]["fix"].lower() and "127.0.0.1" in e["error"]["fix"] or "localhost" in e["error"]["fix"]
    # endpoint non-localhost / path / https rejected
    for badep in ["http://192.168.1.5:11434", "http://example.com:11434", "https://127.0.0.1:11434", "http://127.0.0.1:11434/api", "http://user@127.0.0.1:11434", "http://127.0.0.1:0"]:
        e = _err(core, "local-provider-save", {"root": str(root), "config": {**cfg, "id": "bad_ep", "endpoint": badep}, "confirm": True, "reason": "x"})
        assert e["error"]["code"] == "NF-LMP-002", badep
    # fake local Ollama HTTP server on 127.0.0.1
    srv = _FakeOllama(["qwen-test:latest", "other:1b"]).start()
    try:
        ep2 = f"http://127.0.0.1:{srv.port}"
        cfg2 = {**cfg, "endpoint": ep2, "model": "qwen-test:latest"}
        saved2 = _save(core, root, cfg2, at=AT2)
        chk = _ok(core, "local-model-check", {"root": str(root), "provider_id": "ollama_local", "at": AT2})
        _js("nf-local-check", chk)
        assert chk["transport"] == "ollama_http_localhost" and chk["status"] == "available" and "model_available=true" in chk["detail"]
        # model not pulled -> NF-LMP-025
        _save(core, root, {**cfg2, "model": "missing-model:7b"}, at=AT2)
        e = _err(core, "local-model-check", {"root": str(root), "provider_id": "ollama_local"})
        assert e["error"]["code"] == "NF-LMP-025" and "model_not_pulled" in e["error"]["message"] and "unavailable" in e["error"]["message"]
        # restore model, assemble context, run through fake local Ollama
        _save(core, root, cfg2, at=AT2)
        manifest = _assemble(core, root, call_id="call_ollama", at=AT2)
        run = _run(core, root, pid="ollama_local", call_id="call_ollama", at=AT3)
        _js("nf-local-run", run)
        assert run["mode"] == "ollama_http" and run["model"] == "qwen-test:latest"
        assert run["status"] == "accepted" and run["validation"]["valid"] is True
        assert run["network"]["transport"] == "ollama_http_localhost" and run["network"]["core_outbound"] == "none"
        assert run["context_digest"] == manifest["context_digest"] and run["output"]["text"].endswith("fake-ollama")
        assert run["usage"]["input_tokens"] == 12 and run["usage"]["output_tokens"] == 7 and run["usage"]["total_tokens"] == 19
        posts = [r for r in srv.records if r["method"] == "POST" and r["path"] == "/api/chat"]
        assert posts, srv.records
        body = posts[-1]["body"]
        assert body["model"] == "qwen-test:latest" and body["stream"] is False and body["format"] == "json"
        user = [m for m in body["messages"] if m["role"] == "user"][0]["content"]
        req_sent = json.loads(user)
        assert req_sent["schema"] == "nf-local-provider-request/1"
        assert req_sent["context"]["call_id"] == "call_ollama"
        assert req_sent["context"]["context_digest"] == manifest["context_digest"]
        assert req_sent["context"]["context_text"] == manifest["context_text"]
        assert req_sent["task"]["task_digest"] == TASK_DIGEST
        # all recorded requests went to localhost server only (fake server holds every record)
        assert all(r["path"] in ("/api/tags", "/api/chat") for r in srv.records)
        assert len(srv.records) >= 3
        assert not (root / "slot-task-acceptances").exists()
        assert not (root / "slot-task-submissions").exists()
        # verify/show ok
        assert _ok(core, "local-model-verify", {"root": str(root), "run_id": run["run_id"]})["ok"] is True
        assert _ok(core, "local-model-show", {"root": str(root), "run_id": run["run_id"]})["run_digest"] == run["run_digest"]
    finally:
        srv.stop()


# ---------------------------------------------------------------- 5. offline run success + context propagation + idempotency

def test_05_offline_run_success_context_propagation_and_idempotency(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    cfg = _cfg("local_stub", env_allowlist=["HTTP_PROXY", "HTTPS_PROXY"])
    saved = _save(core, root, cfg)
    manifest = _assemble(core, root, call_id="call_v651", at=AT)
    env = {"HTTP_PROXY": DEAD_PROXY, "HTTPS_PROXY": DEAD_PROXY, "NF_FAKE_API_KEY": "sk-canary-must-not-leak", "NF_UNLISTED_PROBE": "must-not-forward"}
    task_before = (root / "slot-tasks" / f"{TASK_ID}.json").read_bytes()
    prov_before = (root / "local-providers" / "local_stub.json").read_bytes()
    run = _run(core, root, call_id="call_v651", at=AT3, env=env)
    _js("nf-local-run", run)
    assert run["provider_id"] == "local_stub" and run["mode"] == "command" and run["model"] == "fixture-stub"
    assert run["config_digest"] == saved["config_digest"] and run["task_id"] == TASK_ID and run["task_digest"] == TASK_DIGEST
    assert run["context_call_id"] == "call_v651" and run["context_digest"] == manifest["context_digest"]
    assert run["context_chars"] == len(manifest["context_text"])
    assert run["status"] == "accepted" and run["validation"]["valid"] is True and run["validation"]["issues"] == []
    assert run["validation"]["checks"] and any(c.get("id") == "output_schema" for c in run["validation"]["checks"])
    assert run["output"]["text"].startswith("本地模型验收通过 [inputs/brief.md] ctx=" + manifest["context_digest"][:8])
    assert run["output_digest"] == _digest(run["output"])
    assert run["usage"]["context_digest_seen"] == manifest["context_digest"]
    assert run["usage"]["context_text_chars"] == len(manifest["context_text"])
    assert run["usage"]["context_chars"] == len(manifest["context_text"]) and run["usage"]["output_chars"] == len(_canon(run["output"]).decode("utf-8"))
    assert run["usage"]["model_seen"] == "fixture-stub" and run["usage"]["network_calls"] == 0
    assert run["usage"]["env_proxy_http"] == DEAD_PROXY and set(run["usage"]["env_forwarded"]) == {"HTTP_PROXY", "HTTPS_PROXY"}
    assert run["usage"]["secret_leak_canary_seen"] is False
    assert run["usage"].get("unlisted_probe_seen", False) is False
    assert run["network"] == {"policy": "local_only", "transport": "command_stdio", "core_outbound": "none", "external_network_used": False}
    assert run["run_id"] == "lr_" + run["run_digest"][:16]
    assert run["run_digest"] == _digest({k: v for k, v in run.items() if k not in ("run_id", "run_digest", "duration_ms")})
    # only run record written; no acceptance/submission; task/config untouched
    assert list((root / "local-runs").glob("*.json")) == [root / "local-runs" / f"{run['run_id']}.json"]
    assert not (root / "slot-task-acceptances").exists() and not (root / "slot-task-submissions").exists()
    assert (root / "slot-tasks" / f"{TASK_ID}.json").read_bytes() == task_before
    assert (root / "local-providers" / "local_stub.json").read_bytes() == prov_before
    # idempotent repeat with same at -> same record, still one file
    run2 = _run(core, root, call_id="call_v651", at=AT3, env=env)
    assert run2 == run
    assert len(list((root / "local-runs").glob("*.json"))) == 1
    # show / verify / list parity
    show = _ok(core, "local-model-show", {"root": str(root), "run_id": run["run_id"]})
    assert show == run
    ver = _ok(core, "local-model-verify", {"root": str(root), "run_id": run["run_id"]})
    _js("nf-local-run-verify", ver)
    assert ver["ok"] is True and ver["source"] == "stored" and ver["issues"] == []
    assert ver["run_digest"] == run["run_digest"] == ver["recomputed_run_digest"]
    assert ver["verify_digest"] == _digest({k: v for k, v in ver.items() if k != "verify_digest"})
    assert _ok(core, "local-model-verify", {"root": str(root), "run": run})["ok"] is True
    lst = _ok(core, "local-model-list", {"root": str(root)})
    _js("nf-local-run-list", lst)
    assert lst["count"] == 1 and lst["invalid"] == [] and lst["runs"][0]["run_id"] == run["run_id"]
    assert lst["list_digest"] == _digest({"runs": lst["runs"], "invalid": lst["invalid"]})


# ---------------------------------------------------------------- 6. output validation failures zero write + constraint pack

def test_06_output_validation_failures_zero_write_and_constraint_pack(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    _save(core, root, _cfg("p_ok"))
    for mode, token in [("schema_invalid", "NF-STASK-020"), ("constraint_invalid", "NF-STASK-021"), ("acceptance_invalid", "NF-STASK-022"), ("extra_field", "NF-STASK-020")]:
        pid = "p_" + mode
        _save(core, root, _cfg(pid, mode=mode))
        cid = "call_" + mode
        _assemble(core, root, call_id=cid, at=AT)
        e = _err(core, "local-model-run", {"root": str(root), "provider_id": pid, "task_id": TASK_ID, "call_id": cid, "confirm": True, "reason": "must fail", "by": "tester", "at": AT3})
        assert e["error"]["code"] == "NF-LMP-042", (mode, e["error"])
        assert "reason=output_rejected" in e["error"]["message"] and token in e["error"]["message"], (mode, e["error"]["message"])
        assert e["error"]["fix"]
    assert not (root / "local-runs").exists() or list((root / "local-runs").glob("*.json")) == []
    assert not (root / "slot-task-acceptances").exists() and not (root / "slot-task-submissions").exists()
    # constraint pack attach -> valid output without extra term fails, output with term passes
    pack = {"schema": "nf-constraint-pack/1", "id": "cp_v651_pack", "version": "1.0.0", "title": "V6-51 本地模型约束包", "rules": [
        {"id": "must_extra", "kind": "required_terms", "level": "must", "params": {"terms": ["额外要求"]}},
    ]}
    _ok(core, "constraint-pack-save", {"root": str(root), "pack": pack})
    att = _ok(core, "constraint-attach", {"root": str(root), "target": "task", "task_id": TASK_ID, "pack_id": "cp_v651_pack", "confirm": True, "reason": "v6-51 pack", "at": AT2})
    new_task = att["target_id"]
    assert new_task != TASK_ID
    _save(core, root, _cfg("p_pack_ok", mode="pack_ok"))
    _save(core, root, _cfg("p_pack_invalid", mode="pack_invalid"))
    m = _assemble(core, root, call_id="call_pack_ok", task_id=new_task, at=AT2)
    assert m["task_digest"] == att["target_digest"]
    okrun = _run(core, root, pid="p_pack_ok", call_id="call_pack_ok", at=AT3, task_id=new_task)
    assert okrun["status"] == "accepted"
    assert any(c.get("kind") == "constraint_pack" for c in okrun["validation"]["checks"]), okrun["validation"]["checks"]
    e = _err(core, "local-model-run", {"root": str(root), "provider_id": "p_pack_invalid", "task_id": new_task, "call_id": "call_pack_ok", "confirm": True, "reason": "pack fail", "by": "tester", "at": AT3})
    assert e["error"]["code"] == "NF-LMP-042" and "must_extra" in e["error"]["message"] and "约束包" in e["error"]["message"]
    assert len(list((root / "local-runs").glob("*.json"))) == 1
    assert not (root / "slot-task-acceptances").exists()


# ---------------------------------------------------------------- 7. execution failures / task-context mismatch

def test_07_execution_failures_timeout_nonzero_badjson_and_mismatch_zero_write(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    _save(core, root, _cfg("p_ok"))
    _assemble(core, root, call_id="call_v651", at=AT)
    cases = [
        ("bad_json", {}, "NF-LMP-023", "reason=bad_json"),
        ("empty", {}, "NF-LMP-023", "reason=bad_json"),
        ("nonzero", {}, "NF-LMP-022", "reason=nonzero"),
        ("sleep", {"timeout_ms": 250}, "NF-LMP-021", "reason=timeout"),
    ]
    for mode, over, code, token in cases:
        pid = "p_" + mode
        _save(core, root, _cfg(pid, mode=mode, **over))
        t0 = time.perf_counter()
        e = _err(core, "local-model-run", {"root": str(root), "provider_id": pid, "task_id": TASK_ID, "call_id": "call_v651", "confirm": True, "reason": "x", "by": "tester", "at": AT3})
        assert e["error"]["code"] == code and token in e["error"]["message"], (mode, e["error"])
        assert time.perf_counter() - t0 < 4.0
    _save(core, root, _cfg("p_missing", command=str(tmp_path / "missing-dir" / "missing.exe"), args=[], provider_card_id=None))
    e = _err(core, "local-model-run", {"root": str(root), "provider_id": "p_missing", "task_id": TASK_ID, "call_id": "call_v651", "confirm": True, "reason": "x", "at": AT3})
    assert e["error"]["code"] == "NF-LMP-020" and "reason=command_not_found" in e["error"]["message"]
    # second task -> context manifest belonging to another task is rejected (no mix)
    task2 = json.loads((LFIX / "task.json").read_text(encoding="utf-8"))
    task2["title"] = "V6-51 另一份槽位任务（不匹配）"
    created = _ok(core, "slot-task-create", {"root": str(root), "task": task2, "confirm": True, "reason": "second task", "at": AT2, "by": "tester"})
    t2id = created["task_id"]
    assert t2id != TASK_ID
    _assemble(core, root, call_id="call_other_task", task_id=t2id, at=AT2)
    e = _err(core, "local-model-run", {"root": str(root), "provider_id": "p_ok", "task_id": TASK_ID, "call_id": "call_other_task", "confirm": True, "reason": "mismatch", "at": AT3})
    assert e["error"]["code"] == "NF-LMP-034" and "另一份任务" in e["error"]["message"]
    e = _err(core, "local-model-run", {"root": str(root), "provider_id": "p_ok", "task_id": TASK_ID, "call_id": "call_missing", "confirm": True, "reason": "mismatch", "at": AT3})
    assert e["error"]["code"] == "NF-LMP-034"
    e = _err(core, "local-model-run", {"root": str(root), "provider_id": "p_ok", "task_id": "st_" + "0" * 16, "call_id": "call_v651", "confirm": True, "reason": "mismatch", "at": AT3})
    assert e["error"]["code"] == "NF-LMP-034"
    # nothing written on failures
    assert not (root / "local-runs").exists() or list((root / "local-runs").glob("*.json")) == []
    assert not (root / "slot-task-acceptances").exists() and not (root / "slot-task-submissions").exists()


# ---------------------------------------------------------------- 8. permissions/consent/secret matrix CLI

def test_08_permission_matrix_no_secret_leak_cli(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    cfg_file = tmp_path / "cfg.json"
    cfg_file.write_text(json.dumps(_cfg("local_cli", env_allowlist=["HTTP_PROXY"]), ensure_ascii=False), encoding="utf-8")
    # missing --confirm -> exit 3 NF-LMP-031, zero write
    env = run_cli("--json", "local-model", "config", "--root", str(root), "--config", str(cfg_file), "--reason", "x").envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-LMP-031"
    assert not (root / "local-providers" / "local_cli.json").exists()
    # empty --reason -> NF-LMP-033 zero write
    env = run_cli("--json", "local-model", "config", "--root", str(root), "--config", str(cfg_file), "--confirm", "--reason", "  ").envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-LMP-033"
    assert not (root / "local-providers" / "local_cli.json").exists()
    # save ok
    saved = run_cli("--json", "local-model", "config", "--root", str(root), "--config", str(cfg_file), "--confirm", "--reason", "cli save", "--by", "cli", "--at", AT).envelope()
    assert saved["exit"] == 0 and saved["result"]["id"] == "local_cli"
    # check/show/list read need no confirm/consent
    assert run_cli("--json", "local-model", "show", "--root", str(root), "--id", "local_cli").envelope()["exit"] == 0
    assert run_cli("--json", "local-model", "list", "--root", str(root)).envelope()["exit"] == 0
    chk = run_cli("--json", "local-model", "check", "--root", str(root), "--id", "local_cli", "--at", AT).envelope()
    assert chk["exit"] == 0 and chk["result"]["ok"] is True
    # run gate: no confirm / empty reason -> zero write zero run; no acceptance
    _assemble(core, root, call_id="call_v651", at=AT)
    env = run_cli("--json", "local-model", "run", "--root", str(root), "--provider", "local_cli", "--task-id", TASK_ID, "--call-id", "call_v651", "--reason", "x", "--at", AT3).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-LMP-031"
    env = run_cli("--json", "local-model", "run", "--root", str(root), "--provider", "local_cli", "--task-id", TASK_ID, "--call-id", "call_v651", "--confirm", "--reason", " ", "--at", AT3).envelope()
    assert env["exit"] == 3 and env["error"]["code"] == "NF-LMP-033"
    assert not (root / "local-runs").exists()
    # run with secret canaries in env: not allowlisted -> never reaches stub; only HTTP_PROXY forwarded
    runenv = run_cli("--json", "local-model", "run", "--root", str(root), "--provider", "local_cli", "--task-id", TASK_ID, "--call-id", "call_v651", "--confirm", "--reason", "offline cli run", "--by", "cli", "--at", AT3,
                     env={"HTTP_PROXY": DEAD_PROXY, "NF_FAKE_API_KEY": "sk-super-secret-canary", "NF_STUB_SECRET_TOKEN": "tok-canary", "NF_UNLISTED_PROBE": "probe-canary"})
    assert runenv.returncode == 0, runenv.stderr
    run = runenv.envelope()["result"]
    assert run["usage"]["secret_leak_canary_seen"] is False and run["usage"]["env_forwarded"] == ["HTTP_PROXY"]
    assert run["usage"]["env_proxy_http"] == DEAD_PROXY and run["usage"].get("unlisted_probe_seen", False) is False
    blob = json.dumps(run, ensure_ascii=False)
    for secret in ("sk-super-secret-canary", "tok-canary", "probe-canary"):
        assert secret not in blob
    # saved config never has key/token fields
    cfg_saved = json.loads((root / "local-providers" / "local_cli.json").read_text(encoding="utf-8"))
    assert not any(k.lower() in ("api_key", "token", "secret", "password") for k in cfg_saved)


# ---------------------------------------------------------------- 9. CLI parity + human output + failure reasons

def test_09_cli_parity_human_output_and_failure_reason(core: Path, tmp_path: Path):
    root_a = _fresh_root(tmp_path, "root_a")
    root_b = _fresh_root(tmp_path, "root_b")
    cfg_file = tmp_path / "cfg.json"
    cfg_file.write_text(json.dumps(_cfg("local_parity"), ensure_ascii=False), encoding="utf-8")
    core_saved = _save(core, root_a, _cfg("local_parity"))
    cli_saved = run_cli("--json", "local-model", "config", "--root", str(root_b), "--config", str(cfg_file), "--confirm", "--reason", "v6-51 test", "--by", "tester", "--at", AT).envelope()["result"]
    assert cli_saved == core_saved
    # show/list
    assert run_cli("--json", "local-model", "show", "--root", str(root_b), "--id", "local_parity").envelope()["result"] == core_saved
    assert run_cli("--json", "local-model", "list", "--root", str(root_b)).envelope()["result"] == _ok(core, "local-provider-list", {"root": str(root_a)})
    # check same at -> same report (latency_ms differs!) compare digest fields
    cc = _ok(core, "local-model-check", {"root": str(root_a), "provider_id": "local_parity", "at": AT})
    cl = run_cli("--json", "local-model", "check", "--root", str(root_b), "--id", "local_parity", "--at", AT).envelope()["result"]
    _js("nf-local-check", cl)
    assert cl["config_digest"] == cc["config_digest"] and cl["version"] == cc["version"] and cl["status"] == cc["status"]
    assert cl["provider_id"] == cc["provider_id"] and cl["mode"] == cc["mode"]
    human_check = run_cli("local-model", "check", "--root", str(root_b), "--id", "local_parity", "--at", AT)
    assert human_check.returncode == 0 and "status=available" in human_check.stdout and "version=nf-local-stub 1.0.0" in human_check.stdout
    # context same key, run core vs CLI with same at/by/reason -> same digest fields
    ma = _assemble(core, root_a, call_id="call_v651", at=AT)
    mb = _assemble(core, root_b, call_id="call_v651", at=AT)
    assert ma["context_digest"] == mb["context_digest"]
    ra = _run(core, root_a, pid="local_parity", call_id="call_v651", at=AT3)
    rb = run_cli("--json", "local-model", "run", "--root", str(root_b), "--provider", "local_parity", "--task-id", TASK_ID, "--call-id", "call_v651", "--confirm", "--reason", "v6-51 test run", "--by", "tester", "--at", AT3).envelope()["result"]
    for k in ("run_id", "run_digest", "provider_id", "model", "task_id", "task_digest", "context_digest", "output_digest", "output", "usage", "network", "status", "validation"):
        assert rb[k] == ra[k], k
    # CLI show/list/run-show/runs/verify parity
    assert run_cli("--json", "local-model", "run-show", "--root", str(root_b), "--run-id", rb["run_id"]).envelope()["result"] == rb
    cli_runs = run_cli("--json", "local-model", "runs", "--root", str(root_b)).envelope()["result"]
    core_runs = _ok(core, "local-model-list", {"root": str(root_a)})
    assert cli_runs["count"] == core_runs["count"] == 1 and cli_runs["invalid"] == core_runs["invalid"] == []
    for k in ("run_id", "provider_id", "mode", "model", "task_id", "task_digest", "context_call_id", "context_digest", "output_digest", "status", "at", "by", "run_digest"):
        assert cli_runs["runs"][0][k] == core_runs["runs"][0][k], k
    assert run_cli("--json", "local-model", "verify", "--root", str(root_b), "--run-id", rb["run_id"]).envelope()["result"]["ok"] is True
    run_file = tmp_path / "run.json"
    run_file.write_text(json.dumps(rb, ensure_ascii=False), encoding="utf-8")
    assert run_cli("--json", "local-model", "verify", "--run-file", str(run_file)).envelope()["result"] == _ok(core, "local-model-verify", {"root": str(root_a), "run": rb})
    human_run = run_cli("local-model", "run", "--root", str(root_b), "--provider", "local_parity", "--task-id", TASK_ID, "--call-id", "call_v651", "--confirm", "--reason", "v6-51 test run", "--by", "tester", "--at", AT3)
    assert human_run.returncode == 0 and "status=accepted" in human_run.stdout and "context_digest=" in human_run.stdout and "network=" in human_run.stdout and "usage=" in human_run.stdout
    # human failure reasons present on stderr, exit 3
    _save(core, root_b, _cfg("p_missing_human", command=str(tmp_path / "nope-dir" / "nope.exe"), args=[], provider_card_id=None))
    bad = run_cli("local-model", "check", "--root", str(root_b), "--id", "p_missing_human")
    text = bad.stdout + bad.stderr
    assert bad.returncode == 3 and "NF-LMP-020" in text and "command_not_found" in text and "修复" in text
    badjson = run_cli("--json", "local-model", "check", "--root", str(root_b), "--id", "p_missing_human").envelope()
    assert badjson["exit"] == 3 and badjson["error"]["code"] == "NF-LMP-020" and badjson["error"]["fix"]


# ---------------------------------------------------------------- 10. MCP registry / Studio static

def test_10_registry_mcp_flags_and_studio_static(core: Path, tmp_path: Path):
    reg = _ok(core, "capability-registry", {})
    by = {e["name"]: e for e in reg["entries"]}
    for op in LM_OPS:
        assert by[op]["surfaces"]["cli"] is not None and by[op]["surfaces"]["mcp"] is not None, op
        # every write op has schema-valid example with real output
    for op in WRITE_OPS:
        assert by[op]["examples"], op
        for ex in by[op]["examples"]:
            assert "output" in ex, op
            jsonschema.Draft202012Validator(by[op]["input_schema"]).validate(ex["input"])
            jsonschema.Draft202012Validator(by[op]["output_schema"]).validate(ex["output"])
    nf_tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    tools_by = {t["name"]: t for t in nf_tools["ops"]}
    assert tools_by, list(nf_tools)[:5]
    for op in WRITE_OPS:
        assert tools_by[op]["side_effect"] == "fs_write", op
    for op in READ_OPS:
        assert tools_by[op]["side_effect"] == "none", op
    # Studio static files
    win = REPO / "app" / "windows" / "src" / "NFStudio.App"
    svc = (win.parent / "NFStudio.App.Core" / "LocalModelService.cs").read_text(encoding="utf-8")
    for op in LM_OPS:
        assert op in svc, op
    xaml = (win / "Pages" / "LocalModelPage.xaml").read_text(encoding="utf-8")
    pcs = (win / "Pages" / "LocalModelPage.xaml.cs").read_text(encoding="utf-8")
    for token in ["LocalModelPage", "ProviderList", "CheckResultText", "RunResultText", "FailureReasonText", "RawConfigBox", "ProviderIdBox", "TaskIdBox", "CallIdBox", "ReasonBox", "ConfirmCheck", "AutomationProperties.Name=", "AutomationProperties.LiveSetting=", "AccessKey=", "TabIndex="]:
        assert token in xaml, token
    for token in ["OnConfig", "OnCheck", "OnRun", "OnShow", "OnList", "OnRunShow", "OnVerify", "VirtualKey.Escape", "VirtualKey.Enter", "AutomationProperties"]:
        assert token in pcs, token
    mw = (win / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    apps = (win / "AppServices.cs").read_text(encoding="utf-8")
    assert 'x:Name="LocalModelNav"' in mw and "OnLocalModel" in mwcs and "LocalModelPage" in mwcs
    assert "LocalModelService" in apps and "LocalModels" in apps


# ---------------------------------------------------------------- 11. tamper / verify / list invalid

def test_11_tamper_provider_and_run_records(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    _save(core, root, _cfg("local_stub"))
    _assemble(core, root, call_id="call_v651", at=AT)
    run = _run(core, root, call_id="call_v651", at=AT3)
    rid = run["run_id"]
    # provider tamper: show -> NF-LMP-011; list invalid; check -> NF-LMP-011; restore
    pp = root / "local-providers" / "local_stub.json"
    orig = pp.read_text(encoding="utf-8")
    pp.write_text(orig.replace("fixture-stub", "fixture-evil"), encoding="utf-8")
    e = _err(core, "local-provider-show", {"root": str(root), "provider_id": "local_stub"})
    assert e["error"]["code"] == "NF-LMP-011"
    e = _err(core, "local-model-check", {"root": str(root), "provider_id": "local_stub"})
    assert e["error"]["code"] == "NF-LMP-011"
    pl = _ok(core, "local-provider-list", {"root": str(root)})
    assert pl["count"] == 0 and len(pl["invalid"]) == 1 and pl["invalid"][0]["code"] == "NF-LMP-011" and pl["invalid"][0]["provider_id"] == "local_stub"
    pp.write_text(orig, encoding="utf-8")
    assert _ok(core, "local-provider-show", {"root": str(root), "provider_id": "local_stub"})["config_digest"]
    # run tamper: verify ok=false, show -> 044, list invalid; restore
    rp = root / "local-runs" / f"{rid}.json"
    rorig = rp.read_text(encoding="utf-8")
    rec = json.loads(rorig)
    rec["output"]["text"] = rec["output"]["text"].replace("验收通过", "篡改通过")
    rp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    ver = _ok(core, "local-model-verify", {"root": str(root), "run_id": rid})
    _js("nf-local-run-verify", ver)
    assert ver["ok"] is False and any(i["code"] == "NF-LMP-044" for i in ver["issues"])
    e = _err(core, "local-model-show", {"root": str(root), "run_id": rid})
    assert e["error"]["code"] == "NF-LMP-044"
    rl = _ok(core, "local-model-list", {"root": str(root)})
    assert rl["count"] == 0 and len(rl["invalid"]) == 1 and rl["invalid"][0]["code"] == "NF-LMP-044"
    rp.write_text(rorig, encoding="utf-8")
    assert _ok(core, "local-model-verify", {"root": str(root), "run_id": rid})["ok"] is True
    # rename -> list invalid, show 045/044
    rp.rename(root / "local-runs" / "lr_0000000000000000.json")
    rl2 = _ok(core, "local-model-list", {"root": str(root)})
    assert rl2["count"] == 0 and rl2["invalid"] and rl2["invalid"][0]["run_id"] == "lr_0000000000000000"
    # missing run -> NF-LMP-045
    e = _err(core, "local-model-show", {"root": str(root), "run_id": "lr_" + "f" * 16})
    assert e["error"]["code"] == "NF-LMP-045"
    e = _err(core, "local-model-verify", {"root": str(root), "run_id": "lr_" + "f" * 16})
    assert e["error"]["code"] == "NF-LMP-045"


# ---------------------------------------------------------------- 12. no outbound: dead proxy + TCP canary

def test_12_offline_stub_no_outbound_with_proxy_canary(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    canary = _ProxyCanary().start()
    try:
        proxy = f"http://127.0.0.1:{canary.port}"
        _save(core, root, _cfg("local_offline", env_allowlist=["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"]), at=AT)
        _assemble(core, root, call_id="call_v651", at=AT)
        env = {"HTTP_PROXY": proxy, "HTTPS_PROXY": proxy, "ALL_PROXY": proxy, "NO_PROXY": "", "NF_FAKE_API_KEY": "canary-key"}
        run = _run(core, root, pid="local_offline", call_id="call_v651", at=AT3, env=env)
        assert run["status"] == "accepted" and run["network"]["core_outbound"] == "none" and run["network"]["external_network_used"] is False
        assert run["usage"]["network_calls"] == 0 and run["usage"]["secret_leak_canary_seen"] is False
        assert run["usage"]["env_proxy_http"] == proxy
        assert canary.connections == 0, f"核心或 stub 竟然通过代理发起了 {canary.connections} 个连接"
    finally:
        canary.stop()


# ---------------------------------------------------------------- 13. performance

def test_13_performance_check_run_verify_within_budget(core: Path, tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = _fresh_root(tmp_path)
    _save(core, root, _cfg("local_stub"))
    _assemble(core, root, call_id="call_v651", at=AT)
    t0 = time.perf_counter()
    chk = _ok(core, "local-model-check", {"root": str(root), "provider_id": "local_stub", "at": AT})
    dt_check = time.perf_counter() - t0
    t1 = time.perf_counter()
    run = _run(core, root, call_id="call_v651", at=AT3)
    dt_run = time.perf_counter() - t1
    t2 = time.perf_counter()
    ver = _ok(core, "local-model-verify", {"root": str(root), "run_id": run["run_id"]})
    dt_ver = time.perf_counter() - t2
    t3 = time.perf_counter()
    lst = _ok(core, "local-model-list", {"root": str(root)})
    dt_list = time.perf_counter() - t3
    assert chk["ok"] and ver["ok"] and lst["count"] == 1
    perf_results.append(perf_gate.check_samples("v6_51_e2e.dt_check.max", budget_ms=5000.0, metric="max", samples_ms=[(dt_check) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_51_e2e.dt_run.max", budget_ms=10000.0, metric="max", samples_ms=[(dt_run) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_51_e2e.dt_ver.max", budget_ms=5000.0, metric="max", samples_ms=[(dt_ver) * 1000.0], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_51_e2e.dt_list.max", budget_ms=5000.0, metric="max", samples_ms=[(dt_list) * 1000.0], environment=_perf_env))
    # context manifest big-ish: 300 refs -> run still within budget and exact digest propagated (budget truncation allowed)
    # (简单验证 single run already has deterministic output; timeout path tested in test_03/07)
    perf_results.append(perf_gate.check_samples("v6_51_e2e.run_reported_duration.max", budget_ms=10000.0, metric="max", samples_ms=[run["duration_ms"]], environment=_perf_env))
    perf_gate.enforce(perf_results)


# ---------------------------------------------------------------- 14. regression existing V6-45/48/49/50 semantics

def test_14_regression_v645_v648_v649_v650(core: Path, tmp_path: Path):
    root = _fresh_root(tmp_path)
    # V6-45 task unchanged & submit accepts valid output; V6-48 context verify ok
    m = _assemble(core, root, call_id="call_reg_ctx", at=AT)
    assert m["task_digest"] == TASK_DIGEST and m["task_id"] == TASK_ID
    assert _ok(core, "context-verify", {"root": str(root), "call_id": "call_reg_ctx"})["ok"] is True
    sub = _ok(core, "slot-task-submit", {"root": str(root), "task_id": TASK_ID, "output": VALID_RUN_OUTPUT})
    assert sub["status"] == "accepted"
    # V6-49 constraint pack save/eval still works (required term missing -> violation, present -> pass)
    pack = {"schema": "nf-constraint-pack/1", "id": "cp_v651_reg", "version": "1.0.0", "title": "reg", "rules": [
        {"id": "brand", "kind": "required_terms", "level": "must", "params": {"terms": ["NF"]}},
    ]}
    _ok(core, "constraint-pack-save", {"root": str(root), "pack": pack})
    bad = _ok(core, "constraint-eval", {"root": str(root), "pack_id": "cp_v651_reg", "text": "no brand"})
    assert bad["passed"] is False
    good = _ok(core, "constraint-eval", {"root": str(root), "pack_id": "cp_v651_reg", "text": "NF brand"})
    assert good["passed"] is True
    # V6-50 routing unaffected: provider-routing fixture root still routes local qwen for text-local needs
    pr = tmp_path / "pr_root"
    shutil.copytree(FIX / "provider-routing" / "root", pr)
    needs = json.loads((FIX / "provider-routing" / "needs_text_local.json").read_text(encoding="utf-8"))
    plan = _ok(core, "route-plan", {"root": str(pr), "needs": needs})
    assert plan["chosen"] is not None and plan["chosen"]["provider_id"] == "local_ollama_qwen"
    assert plan["candidate_count"] == 4 and len(plan["candidates"]) == 4
    # V6-50 card/golden intact after our local-fixture operations: route-plan on local-model root unaffected by local-providers dir
    other = _ok(core, "route-plan", {"root": str(root), "needs": needs})
    assert other["chosen"] is not None
