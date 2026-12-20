"""新波次能力正式 CLI 接线测试（task-191）：extension-source HTTP kinds、provider-http chat、integrity 转发、data-source HTTP。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from conftest import CLI_DIR, REPO, run_cli

EXT_FX = REPO / "app" / "fixtures" / "extension_update"


class _Server:
    def __init__(self, ext_dir: Path, ds_json: bytes, provider_reply: dict):
        self.ext_dir = ext_dir
        self.ds_json = ds_json
        self.provider_reply = provider_reply
        self.requests = []
        self.lock = threading.Lock()
        srv_holder = {}

        outer = self
        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a):
                return None
            def _send(self, status, ctype, body):
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                if body:
                    self.wfile.write(body)
                self.close_connection = True
            def do_GET(self):
                with outer.lock:
                    outer.requests.append({"method": "GET", "path": self.path, "headers": dict(self.headers)})
                p = self.path.split("?", 1)[0]
                if p == "/data/plan.json":
                    self._send(200, "application/json", outer.ds_json)
                    return
                if p.startswith("/repo/"):
                    rel = p[len("/repo/"):]
                    fp = outer.ext_dir.joinpath(*[x for x in rel.split("/") if x])
                    if fp.is_file():
                        ct = "application/json" if fp.suffix == ".json" else "text/plain; charset=utf-8"
                        self._send(200, ct, fp.read_bytes())
                        return
                self._send(404, "application/json", b'{"error":"not found"}')
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                with outer.lock:
                    outer.requests.append({"method": "POST", "path": self.path, "headers": dict(self.headers), "body": body})
                p = self.path.split("?", 1)[0]
                if p.endswith("/v1/chat/completions") and p.startswith("/err/"):
                    self._send(401, "application/json", json.dumps({"error": {"message": "bad key " + str(self.headers.get("Authorization")), "type": "auth", "code": "invalid_api_key"}}).encode("utf-8"))
                    return
                if p.endswith("/v1/chat/completions"):
                    self._send(200, "application/json", json.dumps(outer.provider_reply, ensure_ascii=False).encode("utf-8"))
                    return
                self._send(404, "application/json", b'{"error":"not found"}')
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv_holder["srv"] = srv
        self.srv = srv
        self.thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%d" % srv.server_address[1]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.thread.join(timeout=3)


@pytest.fixture
def mock_server():
    ds = [{"title": "A", "priority": 1}, {"title": "B", "priority": 2}]
    reply = {"id": "chatcmpl-mock-1", "model": "mock-model-1", "choices": [{"message": {"role": "assistant", "content": "本地 mock 回复"}, "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}}
    s = _Server(EXT_FX / "folder_source", json.dumps(ds, ensure_ascii=False).encode("utf-8"), reply)
    try:
        yield s
    finally:
        s.close()


def _run(*args, env=None, stdin=None):
    r = run_cli(*args, "--json", env=env, stdin=stdin)
    return r, r.envelope()


def test_extension_source_http_kinds_cli_add_scan_list_updates(tmp_path: Path, mock_server: _Server) -> None:
    root = tmp_path / "root"
    shutil.copytree(EXT_FX / "installed_store", root / "extension-store")
    base = mock_server.base
    r = run_cli("extension-source", "add", "--help")
    assert r.returncode == 0 and "http-index" in r.stdout and "intranet-http" in r.stdout
    r, env = _run("extension-source", "add", "http_a", "--kind", "http-index", "--path", base + "/repo/", "--priority", "50", "--root", str(root))
    assert r.returncode == 0 and env["ok"] is True, r.stdout
    assert env["result"]["source"]["kind"] == "http-index" and env["result"]["source"]["path"] == base + "/repo"
    r, env = _run("extension-source", "add", "http_b", "--kind", "intranet-http", "--path", base + "/repo", "--priority", "10", "--root", str(root))
    assert r.returncode == 0 and env["result"]["source"]["kind"] == "intranet-http"
    r, env = _run("extension-source", "list", "--root", str(root))
    assert r.returncode == 0 and sorted(s["kind"] for s in env["result"]["sources"]) == ["http-index", "intranet-http"]
    r, env = _run("extension-source", "scan", "--root", str(root))
    assert r.returncode == 0, r.stdout
    assert len(env["result"]["sources"]) == 2 and all(s["state"] == "ok" for s in env["result"]["sources"])
    r, env = _run("extension-source", "list-updates", "--root", str(root))
    assert r.returncode == 0, r.stdout
    assert any(u["extension"] == "com.nf.export" and u["available_version"] == "1.2.0" for u in env["result"]["updates"])
    gets = [q["path"] for q in mock_server.requests if q["method"] == "GET"]
    assert "/repo/index.json" in gets and any(p.startswith("/repo/payloads/") for p in gets)
    # invalid URL blocked at CLI without network
    r, env = _run("extension-source", "add", "bad", "--kind", "http-index", "--path", "ftp://127.0.0.1/x", "--root", str(root))
    assert r.returncode == 2 and env["error"]["code"] == "NF-EXTU-001"


def test_provider_http_chat_cli_real_post_secret_not_leaked(mock_server: _Server) -> None:
    secret = "sk-cli-secret-6b1d99"
    envvars = {"NF_TEST_PROVIDER_KEY": secret}
    base = mock_server.base
    r, env = _run("provider-http", "chat", "--base-url", base, "--model", "mock-model",
                  "--message", "user:你好", "--api-key-ref", "env:NF_TEST_PROVIDER_KEY", "--timeout", "5", env=envvars)
    assert r.returncode == 0 and env["ok"] is True, r.stdout
    res = env["result"]
    assert res["schema"] == "nf-provider-http/1" and res["ok"] is True and res["text"] == "本地 mock 回复"
    assert res["status"] == 200 and res["endpoint"] == base + "/v1/chat/completions" and res["usage"]["total_tokens"] == 7
    assert secret not in r.stdout and secret not in r.stderr
    posts = [q for q in mock_server.requests if q["method"] == "POST" and q["path"] == "/v1/chat/completions"]
    assert len(posts) == 1 and posts[0]["headers"].get("Authorization") == "Bearer " + secret
    body = json.loads(posts[0]["body"].decode("utf-8"))
    assert body["model"] == "mock-model" and body["messages"] == [{"role": "user", "content": "你好"}]
    # --messages stdin/JSON form
    r, env = _run("provider-http", "chat", "--base-url", base + "/", "--model", "mock-model", "--messages",
                  json.dumps([{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]), env=envvars)
    assert r.returncode == 0 and env["result"]["ok"] is True
    # provider HTTP error: sanitized, no secret, nonzero
    r, env = _run("provider-http", "chat", "--base-url", base + "/err", "--model", "mock-model",
                  "--message", "hi", "--api-key-ref", "env:NF_TEST_PROVIDER_KEY", env=envvars)
    assert r.returncode == 2 and env["ok"] is False and env["error"]["code"] == "NF-E-004"
    assert secret not in r.stdout and secret not in r.stderr
    assert env["result"]["ok"] is False and env["result"]["error"]["reason"] == "http_4xx"
    # plaintext key rejected / missing env → NF-E-003 without request
    before = len(mock_server.requests)
    r, env = _run("provider-http", "chat", "--base-url", base, "--model", "m", "--message", "x", "--api-key-ref", secret)
    assert r.returncode == 2 and env["error"]["code"] == "NF-E-003" and len(mock_server.requests) == before
    r, env = _run("provider-http", "chat", "--base-url", base, "--model", "m", "--message", "x", "--api-key-ref", "env:NF_NO_SUCH_KEY_WAVE")
    assert r.returncode == 2 and env["error"]["code"] == "NF-E-003" and len(mock_server.requests) == before


def test_integrity_cli_forward_keygen_sign_verify_ledger(tmp_path: Path) -> None:
    priv = tmp_path / "priv.bin"; pub = tmp_path / "pub.json"
    r, env = _run("integrity", "keygen", "--private", str(priv), "--public", str(pub))
    assert r.returncode == 0 and env["ok"] is True and env["result"]["ok"] is True, r.stdout
    assert env["result"]["alg"] == "Ed25519" and priv.is_file() and pub.is_file()
    assert len(priv.read_bytes()) == 32
    src = tmp_path / "doc.txt"; src.write_bytes(b"hello integrity\n")
    sig = tmp_path / "doc.txt.sig"
    r, env = _run("integrity", "sign", "--input", str(src), "--key", str(priv), "--out", str(sig))
    assert r.returncode == 0 and env["result"]["ok"] is True and sig.is_file() and env["result"]["signature_path"] == str(sig)
    r, env = _run("integrity", "verify", "--input", str(src), "--signature", str(sig), "--public", str(pub))
    assert r.returncode == 0 and env["result"]["verified"] is True
    src.write_bytes(b"tampered\n")
    r, env = _run("integrity", "verify", "--input", str(src), "--signature", str(sig), "--public", str(pub))
    assert r.returncode == 1 and env["ok"] is False and env["error"]["code"] == "NF-E-003" and "integrity:" in env["error"]["message"]
    ledger = tmp_path / "ledger.json"
    r, env = _run("integrity", "ledger-init", "--ledger", str(ledger))
    assert r.returncode == 0 and env["result"]["ok"] is True and ledger.is_file()
    r, env = _run("integrity", "ledger-append", "--ledger", str(ledger), "--payload", '{"event":"x"}')
    assert r.returncode == 0 and env["result"]["ok"] is True
    r, env = _run("integrity", "ledger-verify", "--ledger", str(ledger), "--entries")
    assert r.returncode == 0 and env["result"]["ok"] is True and env["result"]["ledger"]["ok"] is True
    # independent entry still works
    p = subprocess.run([sys.executable, "-m", "nf_app.integrity_cli", "ledger-verify", "--ledger", str(ledger)],
                       cwd=str(REPO), env={**os.environ, "PYTHONPATH": str(CLI_DIR)}, capture_output=True, text=True, encoding="utf-8")
    assert p.returncode == 0 and json.loads(p.stdout)["ok"] is True


def test_data_source_http_cli_docs_supported(mock_server: _Server, tmp_path: Path) -> None:
    root = tmp_path / "root"
    cfg = {"schema_version": "nf-data-source/1", "id": "ds_http_cli", "name": "HTTP CLI 源", "slot_id": "slot_http",
           "kind": "http-json", "locator": mock_server.base + "/data/plan.json",
           "schema": {"fields": [{"name": "title", "required": True, "type": "string"},
                                  {"name": "priority", "required": True, "type": "integer"}], "primary": "title"},
           "refresh": {"policy": "manual"}}
    cp = tmp_path / "cfg.json"; cp.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    r, env = _run("data-source", "add", "--config", str(cp), "--root", str(root), "--at", "2026-12-20T05:00:00Z", "--by", "alice")
    assert r.returncode == 0 and env["result"]["config"]["kind"] == "http-json", r.stdout
    r, env = _run("data-source", "refresh", "ds_http_cli", "--root", str(root), "--at", "2026-12-20T05:00:00Z")
    assert r.returncode == 0 and env["result"]["state"] == "connected" and env["result"]["row_count"] == 2, r.stdout
    r, env = _run("data-source", "read", "ds_http_cli", "--root", str(root), "--at", "2026-12-20T05:00:00Z")
    assert r.returncode == 0 and env["result"]["rows"][0]["title"] == "A" and env["result"]["rows"][0]["priority"] == 1
    assert "http-json" in run_cli("data-source", "--help").stdout
