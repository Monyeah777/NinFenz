"""V7 真实网络能力 hermetic 集成测试（本地真实 socket HTTP 服务器，无外网/无外部凭证）。

覆盖：
- V7-82 extension-update: http-index / intranet-http 源（GET index.json + payloads、只读 list-updates、
  diff/upgrade/rollback 原样可用；4xx/5xx/timeout/truncated/too_large/重定向限制/仅 http(s)/tamper/index payload hash）；
- V7-84 data-source: http-json / http-csv 源（GET 本地 URL、timeout/max_bytes/Content-Type/charset、schema typed rows、
  manual/on_open/ttl、stale/disconnected、credential_ref env 仅引用名 → Authorization Bearer，secret 不落盘/不输出/不进错误）；
- V7-59/60 真实 OpenAI-compatible POST /v1/chat/completions 适配器（base_url/model/api_key_ref/auth/timeout/
  choices/text/usage/error 解析；4xx/5xx/timeout/truncated/oversize/坏 JSON/缺 key 清理错误无 secret）；
- 共享 net_http 传输：仅 http/https、重定向次数上限、跨 origin 剥离 Authorization/Cookie、URL userinfo 拒绝。

全部由本文件起 threading HTTP server（127.0.0.1 随机端口）真实收发；不调用任何生产端点。
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, FIXTURES, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import data_source as ds  # noqa: E402
from nf_app import extension_update as eu  # noqa: E402
from nf_app import net_http  # noqa: E402
from nf_app import provider_http as ph  # noqa: E402
from nf_app.canonical import loads_strict, sha256_hex  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

EXT_FX = FIXTURES / "extension_update"
DS_FX = FIXTURES / "data_source"
EXT_SCHEMA = SCHEMA_DIR / "extension_update"
DS_SCHEMA = SCHEMA_DIR / "data_source"
EXT = "com.nf.export"
AT1 = "2026-12-20T05:00:00Z"
AT2 = "2026-12-20T05:05:00Z"
AT_TTL_EDGE = "2026-12-20T05:01:00Z"
SECRET = "s3cr3t-net-token-9f3a7c"
PROVIDER_SECRET = "sk-test-secret-7b2d41"

DS_FIELDS = [
    {"name": "title", "required": True, "type": "string"},
    {"name": "priority", "required": True, "type": "integer"},
    {"name": "owner", "required": True, "type": "string"},
    {"name": "approved", "required": True, "type": "boolean"},
    {"name": "weight", "required": True, "type": "number"},
]

_VALIDATORS: dict = {}


# ---------------------------------------------------------------- JSON Schema helpers
def _validate(schema_path: Path, value) -> None:
    v = _VALIDATORS.get(schema_path)
    if v is None:
        raw = schema_path.read_bytes()
        assert raw.endswith(b"\n") and b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf"), schema_path.name
        v = Draft202012Validator(loads_strict(raw))
        _VALIDATORS[schema_path] = v
    errs = sorted(v.iter_errors(value), key=lambda e: list(e.path))
    assert not errs, "%s 校验失败: %s" % (
        schema_path.name, "; ".join(str(e.message) + " at /" + "/".join(str(p) for p in e.path) for e in errs[:5]))


# ---------------------------------------------------------------- local real HTTP server
class _MockApp:
    def __init__(self) -> None:
        self.routes: dict = {}
        self.prefix_routes: list = []
        self.requests: list = []
        self.lock = threading.Lock()

    def route(self, path: str, fn) -> None:
        self.routes[path] = fn

    def mount(self, prefix: str, fn) -> None:
        self.prefix_routes.append((prefix, fn))

    def handle(self, h, method: str) -> None:
        parsed = urlsplit(h.path)
        n = 0
        try:
            n = int(h.headers.get("Content-Length") or "0")
        except ValueError:
            n = 0
        body = h.rfile.read(n) if n > 0 else b""
        rec = {"method": method, "path": parsed.path, "raw_path": h.path,
               "headers": {str(k).lower(): str(v) for k, v in h.headers.items()}, "body": body}
        with self.lock:
            self.requests.append(rec)
        fn = self.routes.get(parsed.path)
        if fn is None:
            for prefix, pfn in sorted(self.prefix_routes, key=lambda x: -len(x[0])):
                if parsed.path.startswith(prefix):
                    fn = pfn
                    break
        if fn is None:
            fn = respond_json({"error": "not found"}, status=404)
        try:
            fn(h, rec)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            h.close_connection = True

    def hits(self, path: str) -> list:
        with self.lock:
            return [r for r in self.requests if r["path"] == path]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:
        return None

    def _dispatch(self) -> None:
        self.server.app.handle(self, self.command)

    do_GET = _dispatch
    do_POST = _dispatch


@pytest.fixture
def mock_http():
    servers: list = []

    def start(app: _MockApp) -> str:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        srv.app = app
        th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        th.start()
        servers.append((srv, th))
        return "http://127.0.0.1:%d" % srv.server_address[1]

    yield start
    for srv, th in servers:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=3)


def _send(h, status: int, headers: dict, body: bytes) -> None:
    h.send_response(status)
    for k, v in headers.items():
        h.send_header(k, v)
    h.send_header("Content-Length", str(len(body)))
    h.send_header("Connection", "close")
    h.end_headers()
    if body:
        h.wfile.write(body)
    h.close_connection = True


def respond(body, *, status: int = 200, content_type: str = "application/json", headers: dict | None = None):
    if isinstance(body, str):
        body = body.encode("utf-8")
    hs = {"Content-Type": content_type}
    if headers:
        hs.update(headers)

    def fn(h, rec) -> None:
        _send(h, status, hs, body)

    return fn


def respond_json(obj, *, status: int = 200):
    return respond(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), status=status)


def redirect(location: str, status: int = 302):
    def fn(h, rec) -> None:
        _send(h, status, {"Location": location, "Content-Type": "text/plain"}, b"")

    return fn


def slow(seconds: float, body, *, content_type: str = "application/json"):
    inner = respond(body, content_type=content_type)

    def fn(h, rec) -> None:
        time.sleep(seconds)
        inner(h, rec)

    return fn


def truncate(content_length: int, partial: bytes, *, content_type: str = "application/json"):
    def fn(h, rec) -> None:
        h.send_response(200)
        h.send_header("Content-Type", content_type)
        h.send_header("Content-Length", str(content_length))
        h.send_header("Connection", "close")
        h.end_headers()
        h.wfile.write(partial)
        try:
            h.wfile.flush()
        except OSError:
            pass
        h.close_connection = True

    return fn


def mount_tree(app: _MockApp, prefix: str, root_dir: Path) -> None:
    def fn(h, rec) -> None:
        rel = rec["path"][len(prefix):]
        parts = [p for p in rel.split("/") if p]
        if any(p in ("..", ".") for p in parts):
            _send(h, 404, {"Content-Type": "application/json"}, b'{"error":"bad path"}')
            return
        p = root_dir.joinpath(*parts)
        if not p.is_file():
            _send(h, 404, {"Content-Type": "application/json"}, b'{"error":"missing"}')
            return
        ct = "application/json" if p.suffix == ".json" else "text/plain; charset=utf-8"
        _send(h, 200, {"Content-Type": ct}, p.read_bytes())

    app.mount(prefix, fn)


# ---------------------------------------------------------------- shared helpers
def _tree_bytes(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _seed_ext(tmp_path: Path) -> Path:
    root = tmp_path / "ext_root"
    shutil.copytree(EXT_FX / "installed_store", root / "extension-store")
    return root


def _ext_candidate() -> dict:
    idx = loads_strict((EXT_FX / "folder_source" / "index.json").read_bytes())
    return idx["extensions"][0]


def _ds_examples() -> dict:
    return json.loads((DS_FX / "examples.json").read_text(encoding="utf-8"))


def _ds_cfg(kind: str, url: str, source_id: str, *, policy: str = "manual", ttl_seconds: int | None = None,
            credential_ref: str | None = None, timeout_seconds: int | None = None, max_bytes: int | None = None,
            fields: list | None = None) -> dict:
    cfg = {
        "schema_version": "nf-data-source/1",
        "id": source_id,
        "name": "HTTP 数据源 " + source_id,
        "slot_id": "slot_http",
        "kind": kind,
        "locator": url,
        "schema": {"fields": copy.deepcopy(fields or DS_FIELDS), "primary": "title"},
        "refresh": {"policy": policy},
    }
    if policy == "ttl":
        cfg["refresh"]["ttl_seconds"] = 60 if ttl_seconds is None else ttl_seconds
    if credential_ref is not None:
        cfg["credential_ref"] = credential_ref
    if timeout_seconds is not None:
        cfg["timeout_seconds"] = timeout_seconds
    if max_bytes is not None:
        cfg["max_bytes"] = max_bytes
    return cfg


def _add_ds(root: Path, tmp_path: Path, cfg: dict) -> dict:
    p = tmp_path / ("cfg_" + cfg["id"] + ".json")
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return ds.add_source(root, p, at=AT1, by="alice")


def _no_secret(text: str, secret: str = SECRET) -> None:
    assert secret not in text, "secret 泄露到输出: %r" % text[:300]


# ---------------------------------------------------------------- T01 V7-82 HTTP source E2E
def test_extension_http_source_list_diff_upgrade_rollback_readonly(tmp_path: Path, mock_http) -> None:
    app = _MockApp()
    base = mock_http(app)
    mount_tree(app, "/repo/", EXT_FX / "folder_source")
    root = _seed_ext(tmp_path)
    add = eu.add_source(root, "http_src", "http-index", base + "/repo/", priority=50)
    _validate(EXT_SCHEMA / "nf-extension-source-result.schema.json", add)
    assert add["source"]["kind"] == "http-index"
    assert add["source"]["path"] == base + "/repo"
    reg = loads_strict((root / eu.REGISTRY_FILE).read_bytes())
    _validate(EXT_SCHEMA / "nf-extension-source-registry.schema.json", reg)
    _validate(EXT_SCHEMA / "nf-extension-source.schema.json", reg["sources"][0])

    sc = eu.scan(root)
    _validate(EXT_SCHEMA / "nf-extension-scan.schema.json", sc)
    assert sc["counts"]["ok"] == 1 and sc["counts"]["invalid"] == 0
    src = sc["sources"][0]
    assert src["state"] == "ok" and src["reason"] is None and src["candidates"][0]["version"] == "1.2.0"

    before = _tree_bytes(root)
    lu = eu.list_updates(root)
    _validate(EXT_SCHEMA / "nf-extension-update-list.schema.json", lu)
    assert _tree_bytes(root) == before, "list-updates 必须只读零写（不自动升级）"
    assert lu["counts"]["updates"] == 1 and lu["counts"]["invalid_sources"] == 0
    row = lu["updates"][0]
    assert (row["extension"], row["current_version"], row["available_version"]) == (EXT, "1.1.0", "1.2.0")
    assert row["source"] == "http_src" and row["source_kind"] == "http-index"
    assert loads_strict((root / "extension-store" / (EXT + ".json")).read_bytes())["active_version"] == "1.1.0"

    df = eu.diff_update(root, EXT, source="http_src")
    _validate(EXT_SCHEMA / "nf-extension-diff.schema.json", df)
    assert df["from"]["version"] == "1.1.0" and df["to"]["version"] == "1.2.0"
    before_upgrade = _tree_bytes(root)
    up = eu.upgrade(root, EXT, source="http_src", confirm=True, by="alice", reason="http 源升级验证", at=AT2,
                    plan_digest=df["plan_digest"])
    _validate(EXT_SCHEMA / "nf-extension-upgrade.schema.json", up)
    assert up["active_version"] == "1.2.0" and up["previous_version"] == "1.1.0" and up["changed"] is True
    assert before_upgrade != _tree_bytes(root)
    ver = eu.verify(root, EXT)
    assert ver["verified"] is True

    rb = eu.rollback(root, EXT, confirm=True, by="alice", reason="http 源回退验证", at=AT2)
    _validate(EXT_SCHEMA / "nf-extension-rollback.schema.json", rb)
    assert rb["active_version"] == "1.1.0" and rb["from_version"] == "1.2.0"
    shown = eu.show(root, EXT)
    assert shown["active_version"] == "1.1.0"

    # 请求形状：全部 GET，index + 真实 payload 路径，无 Authorization/body
    assert app.requests and all(r["method"] == "GET" and not r["body"] for r in app.requests)
    assert all("authorization" not in r["headers"] for r in app.requests)
    paths = {r["path"] for r in app.requests}
    assert "/repo/index.json" in paths
    cand = _ext_candidate()
    for f in cand["files"]:
        assert "/repo/payloads/%s/%s/%s" % (EXT, cand["version"], f["path"]) in paths
    # 升级前后 store 文件真实字节与 payload 一致
    assert (root / "extension-store" / EXT / "1.2.0" / "payload.json").read_bytes() == (
        EXT_FX / "folder_source" / "payloads" / EXT / "1.2.0" / "payload.json").read_bytes()


# ---------------------------------------------------------------- T02 V7-82 kinds/URL validation
def test_extension_http_kinds_url_validation_and_registry_tamper(tmp_path: Path, mock_http) -> None:
    app = _MockApp()
    base = mock_http(app)
    mount_tree(app, "/repo/", EXT_FX / "folder_source")
    root = tmp_path / "root_kinds"
    a = eu.add_source(root, "http_a", "http-index", base + "/repo")
    b = eu.add_source(root, "http_b", "intranet-http", base + "/repo/", priority=10)
    assert a["source"]["kind"] == "http-index" and b["source"]["kind"] == "intranet-http"
    sc = eu.scan(root)
    assert sc["counts"]["ok"] == 2 and sc["counts"]["candidates"] == 2
    assert sorted(s["kind"] for s in sc["sources"]) == ["http-index", "intranet-http"]

    for bad in ("ftp://127.0.0.1/x", "file:///C:/Windows/win.ini", "http://user:pw@127.0.0.1/x",
                "http://127.0.0.1/x?token=1", "http://127.0.0.1/x#frag", "not-a-url", ""):
        with pytest.raises(AppError) as ei:
            eu.add_source(root, "bad_" + str(abs(hash(bad)) % 1000), "http-index", bad)
        assert ei.value.code == "NF-EXTU-001"
        assert len(eu.list_sources(root)["sources"]) == 2

    # 登记表被篡改为非法 HTTP URL → registry_digest 校验前/后被拒
    reg_path = root / eu.REGISTRY_FILE
    reg = loads_strict(reg_path.read_bytes())
    reg["sources"][0]["path"] = "file:///C:/Windows/win.ini"
    reg_path.write_bytes((json.dumps(reg, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8"))
    with pytest.raises(AppError) as ei:
        eu.list_sources(root)
    assert ei.value.code == "NF-EXTU-003"


# ---------------------------------------------------------------- T03 V7-82 failure reasons
def test_extension_http_failure_reasons_4xx_5xx_timeout_truncated_oversize_redirect(tmp_path: Path, mock_http, monkeypatch) -> None:
    app = _MockApp()
    base = mock_http(app)
    ok_json = {"schema": "x", "extensions": [], "index_digest": "0" * 64}
    app.route("/e404/index.json", respond_json({"error": "missing"}, status=404))
    app.route("/e500/index.json", respond_json({"error": "boom"}, status=500))
    app.route("/slow/index.json", slow(0.6, json.dumps(ok_json)))
    app.route("/trunc/index.json", truncate(1000, b'{"schema":'))
    app.route("/large/index.json", respond(b'{"pad":"' + b"x" * (8 * 1024 * 1024) + b'"}'))
    app.route("/tofile/index.json", redirect("file:///C:/Windows/win.ini"))
    app.route("/loop/index.json", redirect("/loop/index.json"))
    app.route("/nohost/index.json", redirect("ftp://127.0.0.1/index.json"))
    root = tmp_path / "root_fail"
    monkeypatch.setattr(eu, "HTTP_TIMEOUT", 0.2)
    specs = [("s404", "/e404", "http_4xx"), ("s500", "/e500", "http_5xx"), ("sslow", "/slow", "http_timeout"),
             ("strunc", "/trunc", "http_truncated"), ("slarge", "/large", "index_too_large"),
             ("sfile", "/tofile", "http_unsafe_redirect"), ("sloop", "/loop", "http_redirect_limit"),
             ("sftp", "/nohost", "http_unsafe_redirect")]
    for sid, way, expected in specs:
        eu.add_source(root, sid, "http-index", base + way)
    # 1) 慢源确实按配置 timeout 快速失败，不挂死
    started = time.monotonic()
    sc = eu.scan(root)
    elapsed = time.monotonic() - started
    assert elapsed < 5.0, elapsed
    by = {s["id"]: s for s in sc["sources"]}
    for sid, _way, expected in specs:
        s = by[sid]
        assert s["state"] == "invalid" and s["reason"] == expected, (sid, s["reason"], s["detail"])
        assert s["detail"] and s["candidates"] == []
    _validate(EXT_SCHEMA / "nf-extension-scan.schema.json", sc)
    # 2) list-updates 对坏源不崩且不自动升级；installed 字节不变
    root_inst = _seed_ext(tmp_path)
    eu.add_source(root_inst, "s404", "http-index", base + "/e404")
    before = _tree_bytes(root_inst)
    lu = eu.list_updates(root_inst)
    _validate(EXT_SCHEMA / "nf-extension-update-list.schema.json", lu)
    assert _tree_bytes(root_inst) == before
    assert lu["updates"] == [] and lu["counts"]["invalid_sources"] == 1
    assert lu["sources"][0]["state"] == "invalid" and lu["sources"][0]["reason"] == "http_4xx"
    assert "HTTP 404" in lu["sources"][0]["detail"]
    # 3) 合法跟随重定向：alias 前缀全部 302 → /repo/...
    app.mount("/alias/", lambda h, rec: redirect("/repo/" + rec["path"][len("/alias/"):])(h, rec))
    mount_tree(app, "/repo/", EXT_FX / "folder_source")
    root_alias = tmp_path / "root_alias"
    eu.add_source(root_alias, "alias", "http-index", base + "/alias")
    sa = eu.scan(root_alias)
    assert sa["sources"][0]["state"] == "ok", sa["sources"][0]
    redir_hits = [r for r in app.requests if r["path"].startswith("/alias/")]
    assert len(redir_hits) >= 2


# ---------------------------------------------------------------- T04 V7-82 tamper detection
def test_extension_http_tamper_payload_and_index_invalid_reason(tmp_path: Path, mock_http) -> None:
    app = _MockApp()
    base = mock_http(app)
    good = EXT_FX / "folder_source"
    tampered = tmp_path / "tampered_src"
    shutil.copytree(good, tampered)
    cand = _ext_candidate()
    victim = tampered / "payloads" / EXT / cand["version"] / cand["files"][0]["path"]
    vb = bytearray(victim.read_bytes())
    vb[0] = vb[0] ^ 0xFF  # 同长度篡改 → bytes 校验通过但 sha256 不符
    victim.write_bytes(bytes(vb))
    mount_tree(app, "/tampered/", tampered)
    root = _seed_ext(tmp_path)
    eu.add_source(root, "tamper", "http-index", base + "/tampered")
    sc = eu.scan(root)
    s = sc["sources"][0]
    assert s["state"] == "invalid" and s["reason"] == "payload_sha256_mismatch", (s["reason"], s.get("detail"))
    before = _tree_bytes(root)
    lu = eu.list_updates(root)
    assert lu["updates"] == [] and lu["counts"]["invalid_sources"] == 1 and _tree_bytes(root) == before
    with pytest.raises(AppError):
        eu.diff_update(root, EXT, source="tamper")
    assert _tree_bytes(root) == before, "tampered 源不得写入任何文件"
    # index 被改但未重算 index_digest → index_digest_mismatch
    bad_index = tmp_path / "bad_index_src"
    shutil.copytree(good, bad_index)
    idx = loads_strict((bad_index / "index.json").read_bytes())
    idx["index_digest"] = ("0" if idx["index_digest"][0] != "0" else "1") + idx["index_digest"][1:]
    (bad_index / "index.json").write_bytes((json.dumps(idx, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
    mount_tree(app, "/badindex/", bad_index)
    root2 = tmp_path / "root_badindex"
    eu.add_source(root2, "badidx", "http-index", base + "/badindex")
    sc2 = eu.scan(root2)
    s2 = sc2["sources"][0]
    assert s2["state"] == "invalid" and s2["reason"] == "index_digest_mismatch", (s2["reason"], s2.get("detail"))


# ---------------------------------------------------------------- T05 V7-84 JSON/CSV typed rows + auth/secret
def test_data_source_http_json_csv_typed_rows_auth_secret_never_persisted(tmp_path: Path, mock_http, monkeypatch) -> None:
    monkeypatch.setenv("NF_NET_DS_TOKEN", SECRET)
    app = _MockApp()
    base = mock_http(app)
    ex = _ds_examples()
    json_body = (DS_FX / "sources" / "release-plan.json").read_bytes()
    app.route("/data/plan.json", respond(json_body, content_type="application/json; charset=utf-8"))
    csv_text = (DS_FX / "sources" / "release-plan.csv").read_text(encoding="utf-8-sig")
    app.route("/data/plan.csv", respond(csv_text.encode("gbk"), content_type="text/csv; charset=gbk"))
    root = tmp_path / "ds_root"

    cfg_j = _ds_cfg("http-json", base + "/data/plan.json", "ds_http_json", credential_ref="env:NF_NET_DS_TOKEN")
    add_j = _add_ds(root, tmp_path, cfg_j)
    _validate(DS_SCHEMA / "nf-data-source-add.schema.json", add_j)
    _validate(DS_SCHEMA / "nf-data-source.schema.json", add_j["config"])
    assert add_j["config"]["kind"] == "http-json" and add_j["config"]["locator"].startswith("http://127.0.0.1:")
    rr = ds.refresh_source(root, "ds_http_json", at=AT1)
    _validate(DS_SCHEMA / "nf-data-source-refresh.schema.json", rr)
    assert rr["state"] == "connected" and rr["connected"] is True and rr["reason"] is None
    assert rr["row_count"] == 3 and rr["rows_digest"] == ex["rows_digest"]
    assert rr["source_bytes"] == len(json_body) and rr["source_sha256"] == sha256_hex(json_body)
    rd = ds.read_source(root, "ds_http_json", at=AT1)
    _validate(DS_SCHEMA / "nf-data-source-read.schema.json", rd)
    assert rd["rows"] == ex["expected_rows"]
    assert [type(r["priority"]) for r in rd["rows"]] == [int, int, int]
    assert all(type(r["approved"]) is bool for r in rd["rows"])
    assert all(type(r["weight"]) is float for r in rd["rows"])
    assert rd["credential_ref"] == "env:NF_NET_DS_TOKEN" and rd["kind"] == "http-json"
    hits = app.hits("/data/plan.json")
    assert len(hits) == 1 and hits[0]["method"] == "GET" and hits[0]["body"] == b""
    assert hits[0]["headers"]["authorization"] == "Bearer " + SECRET
    assert hits[0]["headers"]["accept"] == "application/json"

    cfg_c = _ds_cfg("http-csv", base + "/data/plan.csv", "ds_http_csv")
    add_c = _add_ds(root, tmp_path, cfg_c)
    _validate(DS_SCHEMA / "nf-data-source-add.schema.json", add_c)
    rc = ds.refresh_source(root, "ds_http_csv", at=AT1)
    _validate(DS_SCHEMA / "nf-data-source-refresh.schema.json", rc)
    assert rc["state"] == "connected" and rc["rows_digest"] == ex["rows_digest"], rc
    rdc = ds.read_source(root, "ds_http_csv", at=AT1)
    assert rdc["rows"] == ex["expected_rows"]
    assert rdc["rows"][0]["title"] == "星桥 3.0 发布"
    ch = app.hits("/data/plan.csv")
    assert len(ch) == 1 and "authorization" not in ch[0]["headers"]
    assert ch[0]["headers"]["accept"] == "text/csv"

    # 整个过程 config/cache/status/list/show/refresh/read 输出与磁盘字节均不含 secret
    outputs = [add_j, rr, rd, add_c, rc, rdc, ds.list_sources(root), ds.show_source(root, "ds_http_json"),
               ds.status_source(root, "ds_http_json", at=AT1)]
    blob = json.dumps(outputs, ensure_ascii=False)
    _no_secret(blob)
    for name, data in _tree_bytes(root).items():
        _no_secret(data.decode("utf-8", "replace"))
        if name.endswith(".json"):
            assert "authorization" not in data.decode("utf-8").lower(), name
    assert "NF_NET_DS_TOKEN" in (root / ds.CACHE_DIR / "ds_http_json.json").read_text(encoding="utf-8")


# ---------------------------------------------------------------- T06 V7-84 disconnected matrix/recovery
def test_data_source_http_failure_matrix_disconnected_then_recover(tmp_path: Path, mock_http, monkeypatch) -> None:
    monkeypatch.delenv("NF_NET_UNSET_TOKEN", raising=False)
    app = _MockApp()
    base = mock_http(app)
    good = '[{"title":"ok"}]'
    app.route("/s/notfound.json", respond_json({"error": "gone"}, status=404))
    app.route("/s/error.json", respond_json({"error": "boom"}, status=500))
    app.route("/s/slow.json", slow(1.4, good))
    app.route("/s/trunc.json", truncate(400, b'[{"title":'))
    app.route("/s/big.json", respond(good + " " * 200))
    app.route("/s/redir.json", redirect("file:///C:/Windows/win.ini"))
    app.route("/s/loop.json", redirect("/s/loop.json"))
    app.route("/s/badjson.json", respond(b"not-json", content_type="application/json"))
    app.route("/s/missingcred.json", respond(good))
    fields = [{"name": "title", "required": True, "type": "string"}]
    root = tmp_path / "ds_fail_root"
    specs = [
        ("ds_f404", "http-json", "/s/notfound.json", {}, "http_4xx"),
        ("ds_f500", "http-json", "/s/error.json", {}, "http_5xx"),
        ("ds_fslow", "http-json", "/s/slow.json", {"timeout_seconds": 1}, "http_timeout"),
        ("ds_ftrunc", "http-json", "/s/trunc.json", {}, "http_truncated"),
        ("ds_fbig", "http-json", "/s/big.json", {"max_bytes": 40}, "http_too_large"),
        ("ds_fredir", "http-json", "/s/redir.json", {}, "http_unsafe_redirect"),
        ("ds_floop", "http-json", "/s/loop.json", {}, "http_redirect_limit"),
        ("ds_fbadjson", "http-json", "/s/badjson.json", {}, "json_invalid"),
        ("ds_fcred", "http-json", "/s/missingcred.json", {"credential_ref": "env:NF_NET_UNSET_TOKEN"}, "credential_missing"),
    ]
    for sid, kind, way, extra, expected in specs:
        cfg = _ds_cfg(kind, base + way, sid, fields=fields, **extra)
        add = _add_ds(root, tmp_path, cfg)
        _validate(DS_SCHEMA / "nf-data-source-add.schema.json", add)
        _validate(DS_SCHEMA / "nf-data-source.schema.json", add["config"])
        rr = ds.refresh_source(root, sid, at=AT1)
        _validate(DS_SCHEMA / "nf-data-source-refresh.schema.json", rr)
        assert rr["state"] == "disconnected" and rr["connected"] is False, (sid, rr["state"], rr["reason"])
        assert isinstance(rr["reason"], str) and rr["reason"].startswith(expected), (sid, rr["reason"], expected)
        assert rr["rows_seen"] == 0 and rr["row_count"] == 0
        st = ds.status_source(root, sid, at=AT1)
        assert st["state"] == "disconnected" and st["connected"] is False and st["needs_refresh"] is True
        with pytest.raises(AppError) as ei:
            ds.read_source(root, sid, at=AT1)
        assert ei.value.code == "NF-DSA-005", (sid, ei.value.code, ei.value.message)
        assert ei.value.result["state"] == "disconnected" and "rows" not in ei.value.result
    # verify: disconnected cache → stale (NF-DSA-004)，不返回 rows
    with pytest.raises(AppError) as ei:
        ds.verify_sources(root, "ds_f404", at=AT1)
    assert ei.value.code == "NF-DSA-004" and ei.value.result["state"] == "stale"
    # 修复 404 路由后 refresh 恢复 connected/read 可用
    app.route("/s/notfound.json", respond(good))
    rr2 = ds.refresh_source(root, "ds_f404", at=AT2)
    assert rr2["state"] == "connected" and rr2["row_count"] == 1
    rd = ds.read_source(root, "ds_f404", at=AT2)
    assert rd["rows"] == [{"title": "ok"}]
    # Content-Type 不符 → http_content_type；坏编码 → http_encoding
    app.route("/s/wrongct.json", respond(good, content_type="text/csv"))
    app.route("/s/badenc.json", respond(b'[{"title":"x"}]', content_type="application/json; charset=no-such-enc"))
    for sid, way, expected in (("ds_fct", "/s/wrongct.json", "http_content_type"), ("ds_fenc", "/s/badenc.json", "http_encoding")):
        _add_ds(root, tmp_path, _ds_cfg("http-json", base + way, sid, fields=fields))
        rr = ds.refresh_source(root, sid, at=AT1)
        assert rr["state"] == "disconnected" and rr["reason"].startswith(expected), (sid, rr["reason"])
    # 非 http(s) URL 在 add 即拒（NF-DSA-001），不发请求
    for bad_url in ("file:///C:/Windows/win.ini", "ftp://127.0.0.1/x", "http://user:pw@127.0.0.1/x"):
        cfg = _ds_cfg("http-json", bad_url, "ds_badurl", fields=fields)
        with pytest.raises(AppError) as ei:
            _add_ds(root, tmp_path, cfg)
        assert ei.value.code == "NF-DSA-001"
        assert not (root / ds.SOURCES_DIR / "ds_badurl.json").exists()
    # 旧本地 kind 仍拒绝 HTTP 专属字段
    local_cfg = _ds_cfg("json", "source-data/release-plan.json", "ds_local_timeout", fields=fields)
    local_cfg["timeout_seconds"] = 3
    with pytest.raises(AppError) as ei:
        _add_ds(root, tmp_path, local_cfg)
    assert ei.value.code == "NF-DSA-001"


# ---------------------------------------------------------------- T07 V7-84 policies/ttl/stale/verify/tamper
def test_data_source_http_policies_ttl_stale_on_open_manual_verify_tamper(tmp_path: Path, mock_http) -> None:
    app = _MockApp()
    base = mock_http(app)
    fields = [{"name": "title", "required": True, "type": "string"}]
    # on_open: 每次 read 重新 GET，能拿到变化的远端数据
    state = {"n": 0}
    def dynamic(h, rec):
        state["n"] += 1
        respond_json([{"title": "v%d" % state["n"]}])(h, rec)
    app.route("/p/dyn.json", dynamic)
    app.route("/p/static.json", respond_json([{"title": "ttl"}]))
    manual_state = {"body": '[{"title":"m1"}]'}
    app.route("/p/manual.json", lambda h, rec: respond(manual_state["body"])(h, rec))
    root = tmp_path / "ds_policy_root"
    _add_ds(root, tmp_path, _ds_cfg("http-json", base + "/p/dyn.json", "ds_onopen", policy="on_open", fields=fields))
    r1 = ds.read_source(root, "ds_onopen", at=AT1)
    r2 = ds.read_source(root, "ds_onopen", at=AT2)
    assert r1["rows"] == [{"title": "v1"}] and r2["rows"] == [{"title": "v2"}]
    assert len(app.hits("/p/dyn.json")) == 2
    _validate(DS_SCHEMA / "nf-data-source-read.schema.json", r2)

    _add_ds(root, tmp_path, _ds_cfg("http-json", base + "/p/static.json", "ds_ttl", policy="ttl", ttl_seconds=60, fields=fields))
    rr = ds.refresh_source(root, "ds_ttl", at=AT1)
    assert rr["state"] == "connected" and rr["expires_at"] == AT_TTL_EDGE
    st_ok = ds.status_source(root, "ds_ttl", at=AT1)
    assert st_ok["state"] == "connected" and st_ok["connected"] is True
    st_exp = ds.status_source(root, "ds_ttl", at=AT_TTL_EDGE)
    _validate(DS_SCHEMA / "nf-data-source-status.schema.json", st_exp)
    assert st_exp["state"] == "stale" and st_exp["reason"].startswith("ttl_expired") and st_exp["connected"] is False
    with pytest.raises(AppError) as ei:
        ds.read_source(root, "ds_ttl", at=AT_TTL_EDGE)
    assert ei.value.code == "NF-DSA-004" and ei.value.result["state"] == "stale" and "rows" not in ei.value.result
    with pytest.raises(AppError) as ei2:
        ds.verify_sources(root, "ds_ttl", at=AT_TTL_EDGE)
    assert ei2.value.code == "NF-DSA-004" and ei2.value.result["state"] == "stale"
    # verify current（TTL 内）不联网
    before_hits = len(app.hits("/p/static.json"))
    vf = ds.verify_sources(root, "ds_ttl", at=AT1)
    _validate(DS_SCHEMA / "nf-data-source-verify.schema.json", vf)
    assert vf["state"] == "current" and vf["verified"] is True
    assert len(app.hits("/p/static.json")) == before_hits, "status/verify 不应联网"
    rr2 = ds.refresh_source(root, "ds_ttl", at=AT_TTL_EDGE)
    assert rr2["state"] == "connected"
    assert ds.read_source(root, "ds_ttl", at=AT_TTL_EDGE)["rows"] == [{"title": "ttl"}]

    _add_ds(root, tmp_path, _ds_cfg("http-json", base + "/p/manual.json", "ds_manual", fields=fields))
    rm = ds.refresh_source(root, "ds_manual", at=AT1)
    assert rm["state"] == "connected" and rm["row_count"] == 1
    manual_state["body"] = '[{"title":"m2"},{"title":"m3"}]'
    hits_before = len(app.hits("/p/manual.json"))
    rd = ds.read_source(root, "ds_manual", at=AT2)
    assert rd["rows"] == [{"title": "m1"}] and len(app.hits("/p/manual.json")) == hits_before
    rm2 = ds.refresh_source(root, "ds_manual", at=AT2)
    assert rm2["state"] == "connected" and rm2["row_count"] == 2
    assert ds.read_source(root, "ds_manual", at=AT2)["rows"] == [{"title": "m2"}, {"title": "m3"}]

    # cache 篡改 fail-closed NF-DSA-003
    cp = root / ds.CACHE_DIR / "ds_manual.json"
    cache = loads_strict(cp.read_bytes())
    cache["rows"][0]["title"] = "tampered"
    cp.write_bytes((json.dumps(cache, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8"))
    with pytest.raises(AppError) as ei3:
        ds.read_source(root, "ds_manual", at=AT2)
    assert ei3.value.code == "NF-DSA-003"
    with pytest.raises(AppError) as ei4:
        ds.verify_sources(root, "ds_manual", at=AT2)
    assert ei4.value.code == "NF-DSA-003"


# ---------------------------------------------------------------- T08 V7-84 redirect safety
def test_data_source_http_redirects_follow_and_cross_origin_strips_authorization(tmp_path: Path, mock_http, monkeypatch) -> None:
    monkeypatch.setenv("NF_NET_DS_TOKEN", SECRET)
    app_a = _MockApp()
    app_b = _MockApp()
    base_a = mock_http(app_a)
    base_b = mock_http(app_b)
    ex = _ds_examples()
    body = (DS_FX / "sources" / "release-plan.json").read_bytes()
    app_a.route("/same.json", redirect("/data/plan.json"))
    app_a.route("/data/plan.json", respond(body, content_type="application/json; charset=utf-8"))
    app_b.route("/landing.json", respond(body, content_type="application/json; charset=utf-8"))
    app_a.route("/cross.json", redirect(base_b + "/landing.json"))
    root = tmp_path / "ds_redirect_root"
    # 同源重定向：保留 Authorization
    _add_ds(root, tmp_path, _ds_cfg("http-json", base_a + "/same.json", "ds_same_redir", credential_ref="env:NF_NET_DS_TOKEN"))
    rr = ds.refresh_source(root, "ds_same_redir", at=AT1)
    assert rr["state"] == "connected" and rr["row_count"] == 3
    hits = app_a.hits("/data/plan.json")
    assert len(hits) == 1 and hits[0]["headers"].get("authorization") == "Bearer " + SECRET
    assert len(app_a.hits("/same.json")) == 1
    # 跨 origin 重定向：不转发 Authorization/Cookie
    _add_ds(root, tmp_path, _ds_cfg("http-json", base_a + "/cross.json", "ds_cross_redir", credential_ref="env:NF_NET_DS_TOKEN"))
    rr2 = ds.refresh_source(root, "ds_cross_redir", at=AT1)
    assert rr2["state"] == "connected" and rr2["rows_digest"] == ex["rows_digest"]
    bhits = app_b.hits("/landing.json")
    assert len(bhits) == 1
    assert "authorization" not in bhits[0]["headers"] and "cookie" not in bhits[0]["headers"]
    ahits = app_a.hits("/cross.json")
    assert ahits and ahits[0]["headers"].get("authorization") == "Bearer " + SECRET
    # 重定向到非 http(s) 拒绝（不发第二跳）
    app_a.route("/tobad.json", redirect("file:///C:/Windows/win.ini"))
    _add_ds(root, tmp_path, _ds_cfg("http-json", base_a + "/tobad.json", "ds_bad_redir"))
    rr3 = ds.refresh_source(root, "ds_bad_redir", at=AT1)
    assert rr3["state"] == "disconnected" and rr3["reason"].startswith("http_unsafe_redirect")
    blob = json.dumps([rr, rr2, rr3], ensure_ascii=False)
    _no_secret(blob)


# ---------------------------------------------------------------- T09 V7-84 CLI works without cli.py changes
def test_data_source_http_cli_add_refresh_read_subprocess(tmp_path: Path, mock_http) -> None:
    app = _MockApp()
    base = mock_http(app)
    ex = _ds_examples()
    body = (DS_FX / "sources" / "release-plan.json").read_bytes()
    app.route("/cli/plan.json", respond(body, content_type="application/json; charset=utf-8"))
    root = tmp_path / "ds_cli_root"
    cfg_path = tmp_path / "ds_cli_cfg.json"
    cfg_path.write_text(json.dumps(_ds_cfg("http-json", base + "/cli/plan.json", "ds_http_cli", credential_ref="env:NF_NET_CLI_TOKEN"),
                                  ensure_ascii=False), encoding="utf-8")
    env = {"NF_NET_CLI_TOKEN": SECRET}
    add = run_cli("--json", "data-source", "--root", str(root), "add", "--config", str(cfg_path), "--at", AT1, "--by", "alice", env=env)
    aenv = add.envelope()
    assert aenv["exit"] == 0 and aenv["ok"] is True, aenv
    assert aenv["result"]["config"]["kind"] == "http-json"
    _no_secret(add.stdout, SECRET)
    ref = run_cli("--json", "data-source", "--root", str(root), "refresh", "ds_http_cli", "--at", AT1, env=env)
    renv = ref.envelope()
    assert renv["exit"] == 0 and renv["result"]["state"] == "connected", renv
    assert renv["result"]["rows_digest"] == ex["rows_digest"]
    rd = run_cli("--json", "data-source", "--root", str(root), "read", "ds_http_cli", "--at", AT1, env=env)
    rdv = rd.envelope()
    assert rdv["exit"] == 0 and rdv["result"]["rows"] == ex["expected_rows"], rdv
    _no_secret(add.stdout + ref.stdout + rd.stdout, SECRET)
    assert app.hits("/cli/plan.json")[0]["headers"]["authorization"] == "Bearer " + SECRET
    # 未带 token 的 CLI 子进程 → credential_missing(disconnected) 但仍 exit0，且不泄露任何值
    ref2 = run_cli("--json", "data-source", "--root", str(root), "refresh", "ds_http_cli", "--at", AT2)
    renv2 = ref2.envelope()
    assert renv2["exit"] == 0 and renv2["result"]["state"] == "disconnected"
    assert renv2["result"]["reason"].startswith("credential_missing")
    _no_secret(ref2.stdout, SECRET)


# ---------------------------------------------------------------- T10 provider HTTP success
def test_provider_http_chat_completion_success_request_shape_usage_and_no_secret(tmp_path: Path, mock_http, monkeypatch) -> None:
    monkeypatch.setenv("NF_NET_PROVIDER_KEY", PROVIDER_SECRET)
    app = _MockApp()
    base = mock_http(app)
    seen: list = []
    def chat_ok(h, rec):
        payload = json.loads(rec["body"].decode("utf-8"))
        seen.append(payload)
        respond_json({
            "id": "chatcmpl-test-1", "object": "chat.completion", "model": "mock-gpt-1",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "你好，世界"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        })(h, rec)
    app.route("/v1/chat/completions", chat_ok)
    msgs = [{"role": "system", "content": "你是助手"}, {"role": "user", "content": "打个招呼"}]
    res = ph.chat_completion(base, "mock-gpt-1", msgs, api_key_ref="env:NF_NET_PROVIDER_KEY", timeout=3.0,
                             max_tokens=32, temperature=0.2)
    assert res["schema"] == "nf-provider-http/1" and res["ok"] is True and res["status"] == 200
    assert res["text"] == "你好，世界" and res["finish_reason"] == "stop"
    assert res["usage"] == {"input_tokens": 11, "output_tokens": 7, "total_tokens": 18}
    assert res["response_id"] == "chatcmpl-test-1" and res["response_model"] == "mock-gpt-1"
    assert res["endpoint"] == base + "/v1/chat/completions" and res["error"] is None
    hit = app.hits("/v1/chat/completions")[0]
    assert hit["method"] == "POST" and hit["path"] == "/v1/chat/completions"
    assert hit["headers"]["content-type"] == "application/json"
    assert hit["headers"]["accept"] == "application/json"
    assert hit["headers"]["authorization"] == "Bearer " + PROVIDER_SECRET
    assert seen[0]["model"] == "mock-gpt-1" and seen[0]["messages"] == msgs
    assert seen[0]["max_tokens"] == 32 and seen[0]["temperature"] == 0.2
    assert PROVIDER_SECRET not in json.dumps(res, ensure_ascii=False)
    # base_url 已带 /v1 也拼到同一 endpoint；不带 key 引用则不发 Authorization
    res2 = ph.chat_completion(base + "/v1", "mock-gpt-1", [{"role": "user", "content": "hi"}])
    assert res2["ok"] is True and res2["endpoint"] == base + "/v1/chat/completions"
    hits = app.hits("/v1/chat/completions")
    assert len(hits) == 2 and "authorization" not in hits[1]["headers"]
    # endpoint 已完整给出时不重复追加
    assert ph.endpoint_for(base + "/v1/chat/completions") == base + "/v1/chat/completions"
    assert ph.endpoint_for(base + "/api/v1") == base + "/api/v1/chat/completions"
    assert ph.endpoint_for(base) == base + "/v1/chat/completions"
    # content 片段数组也解析为 text
    app.route("/alt/v1/chat/completions", respond_json({"choices": [{"message": {"content": [
        {"type": "text", "text": "A"}, {"type": "text", "text": "B"}]}}], "usage": {"input_tokens": 2, "output_tokens": 1}}))
    res3 = ph.chat_completion(base + "/alt", "m", [{"role": "user", "content": "x"}])
    assert res3["text"] == "AB" and res3["usage"]["total_tokens"] == 3


# ---------------------------------------------------------------- T11 provider HTTP errors
def test_provider_http_errors_4xx5xx_timeout_truncated_oversize_missing_key_no_secret(mock_http, monkeypatch) -> None:
    monkeypatch.delenv("NF_NET_PROVIDER_MISSING", raising=False)
    monkeypatch.setenv("NF_NET_PROVIDER_KEY", PROVIDER_SECRET)
    app = _MockApp()
    base = mock_http(app)
    app.route("/e401/v1/chat/completions", respond_json({"error": {
        "message": "Incorrect API key provided: " + PROVIDER_SECRET, "type": "invalid_request_error", "code": "invalid_api_key"}}, status=401))
    app.route("/e500/v1/chat/completions", respond_json({"error": {"message": "upstream boom", "type": "server_error"}}, status=500))
    app.route("/badjson/v1/chat/completions", respond(b"not-json", content_type="application/json"))
    app.route("/nochoices/v1/chat/completions", respond_json({"choices": [], "usage": {}}))
    app.route("/err200/v1/chat/completions", respond_json({"error": {"message": "rate limited " + PROVIDER_SECRET, "type": "rate_limit"}}))
    app.route("/slow/v1/chat/completions", slow(0.9, json.dumps({"choices": [{"message": {"content": "late"}}]})))
    app.route("/trunc/v1/chat/completions", truncate(500, b'{"cho'))
    app.route("/big/v1/chat/completions", respond_json({"id": "x" * 400, "choices": [{"message": {"content": "big"}}]}))
    app.route("/redir/v1/chat/completions", redirect("file:///C:/Windows/win.ini"))
    msgs = [{"role": "user", "content": "hi"}]
    def expect(path: str, reason: str, *, status=None, kwargs=None):
        with pytest.raises(ph.ProviderHttpError) as ei:
            ph.chat_completion(base + path, "m", msgs, api_key_ref="env:NF_NET_PROVIDER_KEY", **(kwargs or {}))
        exc = ei.value
        assert exc.reason == reason, (path, exc.reason, exc.message)
        if status is not None:
            assert exc.status == status, (path, exc.status)
        assert PROVIDER_SECRET not in exc.message and PROVIDER_SECRET not in str(exc)
        if exc.provider_error is not None:
            assert PROVIDER_SECRET not in json.dumps(exc.provider_error, ensure_ascii=False)
        return exc
    e401 = expect("/e401", "http_4xx", status=401)
    assert e401.provider_error["type"] == "invalid_request_error" and e401.provider_error["code"] == "invalid_api_key"
    assert "***" in e401.provider_error["message"] and "Incorrect API key" in e401.message
    e500 = expect("/e500", "http_5xx", status=500)
    assert e500.provider_error["message"] == "upstream boom"
    expect("/badjson", "invalid_json", status=200)
    expect("/nochoices", "invalid_response", status=200)
    e200 = expect("/err200", "provider_error", status=200)
    assert "***" in e200.provider_error["message"]
    started = time.monotonic()
    expect("/slow", "http_timeout", kwargs={"timeout": 0.25})
    assert time.monotonic() - started < 1.5
    expect("/trunc", "http_truncated")
    expect("/big", "response_too_large", kwargs={"max_bytes": 60})
    expect("/redir", "unsafe_redirect", kwargs={"max_redirects": 2})
    # 未配置 key（env 缺失）→ 不发任何请求；无效明文 key 引用同样拒绝
    before = len(app.requests)
    with pytest.raises(ph.ProviderHttpError) as ei:
        ph.chat_completion(base + "/e401", "m", msgs, api_key_ref="env:NF_NET_PROVIDER_MISSING")
    assert ei.value.reason == "api_key_missing" and len(app.requests) == before
    with pytest.raises(ph.ProviderHttpError) as ei2:
        ph.chat_completion(base + "/e401", "m", msgs, api_key_ref="sk-plain-text")
    assert ei2.value.reason == "invalid_api_key_ref" and len(app.requests) == before
    with pytest.raises(ph.ProviderHttpError) as ei3:
        ph.chat_completion("ftp://127.0.0.1/x", "m", msgs)
    assert ei3.value.reason == "invalid_base_url"
    # try_ 版本返回结构化 failed，不含 secret
    failed = ph.try_chat_completion(base + "/e401", "m", msgs, api_key_ref="env:NF_NET_PROVIDER_KEY")
    assert failed["ok"] is False and failed["text"] is None and failed["error"]["reason"] == "http_4xx"
    assert failed["status"] == 401
    assert PROVIDER_SECRET not in json.dumps(failed, ensure_ascii=False)


# ---------------------------------------------------------------- T12 transport validation + hygiene
def test_net_http_validation_provider_usage_and_file_hygiene() -> None:
    for bad in ("", "not-a-url", "file:///C:/Windows/win.ini", "ftp://127.0.0.1/x", "http://user:pw@127.0.0.1/x",
                "http://127.0.0.1/x#frag", "http://127.0.0.1/a\r\nX-Inject: 1", "http:///nohost"):
        with pytest.raises(net_http.HttpError) as ei:
            net_http.validate_url(bad)
        assert ei.value.reason in ("invalid_url", "unsupported_scheme", "userinfo_forbidden", "fragment_forbidden")
    assert net_http.validate_url("http://127.0.0.1:8080/a?b=1") == "http://127.0.0.1:8080/a?b=1"
    assert net_http.validate_url("https://example.invalid/a") == "https://example.invalid/a"
    assert net_http.join_base("http://127.0.0.1:1/base/", "index.json") == "http://127.0.0.1:1/base/index.json"
    media, charset = net_http.parse_content_type("Application/JSON; charset=GBK")
    assert media == "application/json" and charset == "GBK"
    with pytest.raises(net_http.HttpError):
        net_http.decode_text(b"x", "text/plain; charset=no-such")
    with pytest.raises(net_http.HttpError):
        net_http.decode_text(b"\xff\xfe\xff", "text/plain; charset=utf-8")
    assert ph.normalize_usage({"prompt_tokens": 2, "completion_tokens": 3}) == {
        "input_tokens": 2, "output_tokens": 3, "total_tokens": 5}
    assert ph.normalize_usage({"input_tokens": 4, "output_tokens": 1, "total_tokens": 9}) == {
        "input_tokens": 4, "output_tokens": 1, "total_tokens": 9}
    assert ph.normalize_usage("bad") is None
    for bad_msgs in ([], [{"role": "root", "content": "x"}], [{"role": "user", "content": "x", "extra": 1}]):
        with pytest.raises(ph.ProviderHttpError) as ei:
            ph.chat_completion("http://127.0.0.1:1", "m", bad_msgs)
        assert ei.value.reason == "invalid_request"

    # 旧模块仍保持无网络导入卫生（旧 V7-82/84/59 的纯 Python 门禁不被新能力破坏）
    eu_src = (CLI_DIR / "nf_app" / "extension_update.py").read_text(encoding="utf-8")
    ds_src = (CLI_DIR / "nf_app" / "data_source.py").read_text(encoding="utf-8")
    pt_src = (CLI_DIR / "nf_app" / "provider_trial.py").read_text(encoding="utf-8")
    for banned in ("urllib", "http.client", "socket", "subprocess"):
        assert banned not in eu_src and banned not in ds_src, banned
    for banned in ("urllib", "http.client", "socket", "subprocess", "requests"):
        assert banned not in pt_src, banned
    # 修改/新增文本文件：UTF-8 无 BOM + LF；所有 schema 仍为 closed 且 Draft 2020-12 合法
    files = [CLI_DIR / "nf_app" / "net_http.py", CLI_DIR / "nf_app" / "provider_http.py",
             CLI_DIR / "nf_app" / "extension_update.py", CLI_DIR / "nf_app" / "data_source.py", Path(__file__)]
    for d in (EXT_SCHEMA, DS_SCHEMA):
        files.extend(sorted(d.glob("*.json")))
    for p in files:
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw, p.name
        assert raw.endswith(b"\n"), p.name
        raw.decode("utf-8")
    for d in (EXT_SCHEMA, DS_SCHEMA):
        for p in sorted(d.glob("*.json")):
            obj = loads_strict(p.read_bytes())
            assert obj.get("additionalProperties") is False, p.name
            Draft202012Validator.check_schema(obj)
            # 每个带 properties 的 object schema 都 closed
    def _closed(node):
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                assert "additionalProperties" in node, node.get("title")
            for v in node.values():
                _closed(v)
        elif isinstance(node, list):
            for v in node:
                _closed(v)
    for d in (EXT_SCHEMA, DS_SCHEMA):
        for p in sorted(d.glob("*.json")):
            _closed(loads_strict(p.read_bytes()))
    # repo 根仍存在，避免误用未定义变量
    assert (REPO / "app" / "cli" / "nf_app" / "net_http.py").is_file()
