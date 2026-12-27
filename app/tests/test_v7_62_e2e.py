"""V7-62 权限升级请求（nf-permission-request/1）e2e（14 道）。

T01 11 份 closed schema/夹具摘要复算/NF-PRM-001..007/9 子命令 help/docs §124/plan §10/纯 Python AST/恰好 14 道；
T02 request 明确字段 + pending 零写受保护资源 + 非法输入 001 零写 + 同参数幂等；
T03 未批（pending）/无请求 execute 一律 007 拒绝且受保护资源零写，但 execute_denied 审计留存；
T04 deny 人工闸/记录 reason+human 无 grant/之后 execute 拒零写/再 approve 006；
T05 human by 与自批/机器身份拒绝（approve+deny 均 005 零写）；
T06 approve once → execute 首次成功写资源 + status=used 消耗 → 第二次拒零写（字节不变）+ 审计；
T07 approve class 限 class+allowed_targets+expires_at：越 target/class 拒零写、期内多次成功、到期拒且标 expired；
T08 批准范围不得宽于请求：once 不可批 class、class 仅能缩窄 targets、allowed_class 必须等于请求 class、class 可缩窄 once；
T09 expiry：class 必填且须晚于批准；once 可选 expiry；show effective_status 按 at 计算不改盘；到点/过期拒零写；
T10 revoke：pending 不可撤；approved 撤销后 status/grant=revoked、历史保留、之后 execute 拒零写、重复撤销 006；
T11 audit 全留痕：request/approve/deny/revoke/execute_success/execute_denied 含 actor/at/reason/request_digest/grant_digest，prev 链+摘要复算，--request 过滤；
T12 tamper（request/grant/audit/resource/expiry/重签）→ invalid 003 不修复不重建；stale --expect-digest → 004 零写；
T13 in-process + 真实子进程 CLI 信封/human/--json 位置/--root 位置/错误码/exit/9 子命令；
T14 request 幂等、show/list（坏 JSON 进 invalid 不静默跳过）、性能、新文本 LF 无 BOM、fixture 最终字节摘要、V7-61/V7-54 回归 smoke、无 temp/undefined 落盘、恰好 14 道。
"""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import io
import json
import shutil
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import cli as nf_cli  # noqa: E402
from nf_app import permission_request as pr  # noqa: E402
from nf_app import handoff_pack as hp  # noqa: E402
from nf_app import clarification_box as cb  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, loads_strict  # noqa: E402
from nf_app.errors import AppError  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "permission_request"
ROOT_FX = FX / "root"
EX = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
SCHEMA_ROOT = SCHEMA_DIR / "permission"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-62_PERMISSION_ESCALATION_REQUEST_TOP_BENCHMARK.md"
MODULE = CLI_DIR / "nf_app" / "permission_request.py"
CMD_MODULE = CLI_DIR / "nf_app" / "commands" / "permission_request_cmd.py"
TEST_FILE = Path(__file__).resolve()
ONCE_ID = EX["once"]["id"]
ONCE_GRANT = EX["once"]["grant_id"]
CLASS_ID = EX["class"]["id"]
CLASS_GRANT = EX["class"]["grant_id"]
DENIED_ID = EX["denied"]["id"]
EXPIRES = EX["expires_at"]
VIEW_AT = EX["view_at"]
BOM = b"\xef\xbb\xbf"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
TITLES = {
    "request": "nf-permission-request/1", "grant": "nf-permission-grant/1", "resource": "nf-permission-resource/1",
    "audit": "nf-permission-audit/1", "request_result": "nf-permission-request-result/1", "decision": "nf-permission-decision/1",
    "execute": "nf-permission-execute/1", "show": "nf-permission-show/1", "list": "nf-permission-list/1",
    "verify": "nf-permission-verify/1", "audit_view": "nf-permission-audit-view/1",
}
SUBS = ["request", "show", "list", "approve", "deny", "revoke", "execute", "audit", "verify"]
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
PRM_CODES = ["NF-PRM-%03d" % i for i in range(1, 8)]
FORBIDDEN_IMPORT = {"subprocess", "tempfile", "shutil", "zipfile", "socket", "urllib", "requests", "http",
                    "ftplib", "telnetlib", "openai", "anthropic", "ctypes"}
VALIDATORS: dict[str, Draft202012Validator] = {}
_CACHED_PARSER = None


def AT(n: int) -> str:
    return "2026-12-19T05:%02d:00Z" % n


class _InProcResult:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.returncode = code
        self.stdout = out
        self.stderr = err

    def envelope(self) -> dict:
        text = self.stdout.strip()
        assert text, "stdout 为空；stderr=%s" % self.stderr[:1000]
        assert "\n" not in text, "--json 必须是单行 JSON"
        env = json.loads(text)
        assert set(env) == {"ok", "exit", "result", "error"}, env
        assert env["exit"] == self.returncode, (env["exit"], self.returncode)
        assert env["ok"] is (env["exit"] == 0), env
        if env["exit"] != 0:
            assert env["error"] and env["error"]["code"] and env["error"]["message"] and env["error"]["fix"], env
        return env


def _run_argv(argv: list[str]) -> _InProcResult:
    global _CACHED_PARSER
    out = io.StringIO()
    err = io.StringIO()
    if _CACHED_PARSER is None:
        _CACHED_PARSER = nf_cli.build_parser()
    orig = nf_cli.build_parser
    nf_cli.build_parser = lambda: _CACHED_PARSER
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = nf_cli.main(list(argv))
            except SystemExit as exc:
                code = int(exc.code or 0)
    finally:
        nf_cli.build_parser = orig
    return _InProcResult(int(code or 0), out.getvalue(), err.getvalue())


def _cli(root: Path, *args: str, human: bool = False, root_last: bool = False) -> _InProcResult:
    base = ["permission"] if human else ["--json", "permission"]
    if root_last:
        return _run_argv(base + list(args) + ["--root", str(root)])
    return _run_argv(base + ["--root", str(root)] + list(args))


def _ok(res) -> dict:
    env = res.envelope()
    assert env["ok"] is True and res.returncode == 0, (env, res.stderr[:1200])
    return env["result"]


def _err(res, code: str) -> dict:
    env = res.envelope()
    assert env["ok"] is False and res.returncode == CODES[code]["exit"], (code, env, res.stderr[:800])
    assert env["error"]["code"] == code, env["error"]
    return env


def _raises(code: str, fn) -> AppError:
    with pytest.raises(AppError) as ei:
        fn()
    assert ei.value.code == code, (ei.value.code, ei.value.message)
    return ei.value


def _v(key: str) -> Draft202012Validator:
    v = VALIDATORS.get(key)
    if v is None:
        v = Draft202012Validator(json.loads((SCHEMA_ROOT / pr.SCHEMA_FILES[key]).read_text(encoding="utf-8")))
        VALIDATORS[key] = v
    return v


def _validate(key: str, doc) -> None:
    errs = sorted(_v(key).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))
    assert not errs, (key, [(list(e.absolute_path), e.message[:220]) for e in errs[:5]])


def _copy_root(tmp_path: Path, name: str = "root") -> Path:
    dst = tmp_path / name
    shutil.copytree(ROOT_FX, dst)
    return dst


def _read(path: Path) -> dict:
    return loads_strict(path.read_bytes())


def _put(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_bytes(obj))


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _protected(root: Path) -> dict:
    return _tree(root / pr.PROTECTED_DIR)


def _seq(root: Path, **kw) -> dict:
    kw.setdefault("agent", "agent:writer")
    kw.setdefault("action_class", "draft_update")
    kw.setdefault("targets", ["docs/draft"])
    kw.setdefault("reason", "更新草稿")
    kw.setdefault("scope", "once")
    kw.setdefault("at", AT(0))
    return pr.request(root, **kw)


def _req(root: Path, rid: str) -> dict:
    return _read(root / "permission-requests" / (rid + ".json"))


def _grant(root: Path, gid: str) -> dict:
    return _read(root / "permission-grants" / (gid + ".json"))


def _audit_raw(root: Path) -> dict:
    return _read(root / "permission-audit" / "log.json")


def _seal_request(req: dict) -> dict:
    req["request_digest"] = digest({k: v for k, v in req.items() if k != "request_digest"})
    return req


def _seal_grant(grant: dict) -> dict:
    grant["grant_digest"] = digest({k: v for k, v in grant.items() if k != "grant_digest"})
    return grant


def _seal_audit(doc: dict) -> dict:
    prev = pr.ZERO
    for e in doc["entries"]:
        e["prev_digest"] = prev
        e["entry_digest"] = digest({k: v for k, v in e.items() if k != "entry_digest"})
        prev = e["entry_digest"]
    doc["count"] = len(doc["entries"])
    doc["head_digest"] = prev
    doc["audit_digest"] = digest({k: v for k, v in doc.items() if k != "audit_digest"})
    return doc


def _check_audit_chain(root: Path) -> dict:
    doc = _audit_raw(root)
    entries = doc["entries"]
    prev = pr.ZERO
    for i, e in enumerate(entries):
        assert e["seq"] == i + 1
        assert e["prev_digest"] == prev
        assert e["entry_digest"] == digest({k: v for k, v in e.items() if k != "entry_digest"})
        prev = e["entry_digest"]
    assert doc["count"] == len(entries)
    assert doc["head_digest"] == (entries[-1]["entry_digest"] if entries else pr.ZERO)
    assert doc["audit_digest"] == digest({k: v for k, v in doc.items() if k != "audit_digest"})
    return doc


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_codes_help_docs_ast() -> None:
    assert set(pr.SCHEMA_FILES) == set(TITLES)
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 11
    for key, title in TITLES.items():
        path = SCHEMA_ROOT / pr.SCHEMA_FILES[key]
        raw = path.read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, path
        doc = json.loads(raw.decode("utf-8"))
        assert doc["$schema"] == DRAFT and doc["title"] == title, key
        assert doc["type"] == "object" and doc["additionalProperties"] is False, key
        assert doc.get("required"), key
        Draft202012Validator.check_schema(doc)
    main = json.loads((SCHEMA_ROOT / pr.SCHEMA_FILES["request"]).read_text(encoding="utf-8"))
    for k in ("schema", "id", "created_at", "requester", "action", "reason", "requested_scope", "status",
              "decision", "uses", "revoked", "history", "request_digest"):
        assert k in main["properties"], k
    assert main["properties"]["status"]["enum"] == ["pending", "approved", "denied", "used", "expired", "revoked"]
    for k in ("op", "class", "targets", "payload_digest"):
        assert k in main["$defs"]["action"]["properties"], k
    for k in ("outcome", "confirm", "by", "at", "reason", "scope", "class", "allowed_targets", "expires_at", "grant_id"):
        assert k in main["$defs"]["decision"]["properties"], k
    grant = json.loads((SCHEMA_ROOT / pr.SCHEMA_FILES["grant"]).read_text(encoding="utf-8"))
    for k in ("scope", "action_class", "allowed_targets", "expires_at", "status", "uses_count", "grant_digest", "request_fingerprint"):
        assert k in grant["properties"], k
    audit = json.loads((SCHEMA_ROOT / pr.SCHEMA_FILES["audit"]).read_text(encoding="utf-8"))
    for k in ("actor", "at", "reason", "request_id", "request_digest", "grant_id", "grant_digest", "prev_digest", "entry_digest"):
        assert k in audit["$defs"]["audit_entry"]["properties"], k
    for key in ("actor", "decision", "use", "revocation", "history_entry", "action"):
        assert main["$defs"][key]["additionalProperties"] is False, key
    for code in PRM_CODES:
        assert code in CODES and CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"], code
    assert [CODES[c]["exit"] for c in PRM_CODES] == [1, 2, 3, 3, 1, 1, 1]
    for sub in SUBS:
        res = _run_argv(["permission", sub, "--help"])
        assert res.returncode == 0 and sub in res.stdout, (sub, res.stderr[:300])
    top = _run_argv(["permission", "--help"])
    assert top.returncode == 0
    for sub in SUBS:
        assert sub in top.stdout, sub
    for needle in ("--expires-at", "--allow-target", "--confirm", "--expect-digest", "--payload-digest"):
        assert needle in top.stdout or needle in _run_argv(["permission", "approve", "--help"]).stdout or needle in _run_argv(["permission", "request", "--help"]).stdout, needle
    full = _run_argv(["--help"])
    assert full.returncode == 0 and "permission" in full.stdout
    cli_text = CLI_DOC.read_text(encoding="utf-8")
    bt = chr(96)
    assert "## 124. " + bt + "nf permission" + bt in cli_text and "nf-permission-request/1" in cli_text and "MCP/Studio" in cli_text
    plan_text = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan_text and "test_v7_62_e2e.py" in plan_text and "14 passed" in plan_text, "plan §10 需记录执行结果与 14 passed"
    for mod in (MODULE, CMD_MODULE):
        tree = ast.parse(mod.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                assert n not in FORBIDDEN_IMPORT, (mod.name, n)
    # fixtures: every doc valid + digests recomputed from final LF disk bytes
    for p in sorted(ROOT_FX.rglob("*.json")):
        raw = p.read_bytes()
        assert not raw.startswith(BOM) and b"\r\n" not in raw, p
        doc = loads_strict(raw)
        rel = p.relative_to(ROOT_FX).as_posix()
        if rel.startswith("permission-requests/"):
            _validate("request", doc)
            assert _seal_request(copy.deepcopy(doc))["request_digest"] == doc["request_digest"], rel
        elif rel.startswith("permission-grants/"):
            _validate("grant", doc)
            assert _seal_grant(copy.deepcopy(doc))["grant_digest"] == doc["grant_digest"], rel
        elif rel.startswith("permission-protected/"):
            _validate("resource", doc)
        elif rel == "permission-audit/log.json":
            _validate("audit", doc)
        else:
            raise AssertionError("unexpected fixture file " + rel)
        assert p.read_bytes() == canonical_bytes(doc), rel
    ex_raw = (FX / "examples.json").read_bytes()
    assert not ex_raw.startswith(BOM) and b"\r\n" not in ex_raw
    assert EX["schema"] == "nf-permission-fixtures/1"
    assert _req(ROOT_FX, ONCE_ID)["requester"]["id"] == "agent:writer"
    assert _req(ROOT_FX, ONCE_ID)["status"] == "used"
    assert _req(ROOT_FX, ONCE_ID)["request_digest"] == EX["once"]["request_digest"]
    assert _grant(ROOT_FX, ONCE_GRANT)["grant_digest"] == EX["once"]["grant_digest"]
    assert _req(ROOT_FX, CLASS_ID)["status"] == "approved" and _req(ROOT_FX, CLASS_ID)["request_digest"] == EX["class"]["request_digest"]
    assert _grant(ROOT_FX, CLASS_GRANT)["allowed_targets"] == ["docs/draft"] and _grant(ROOT_FX, CLASS_GRANT)["scope"] == "class"
    assert _grant(ROOT_FX, CLASS_GRANT)["expires_at"] == EXPIRES and _grant(ROOT_FX, CLASS_GRANT)["uses_count"] == 1
    assert _req(ROOT_FX, DENIED_ID)["status"] == "denied" and _req(ROOT_FX, DENIED_ID)["decision"]["grant_id"] is None
    assert not list((ROOT_FX / pr.GRANTS_DIR).glob("*" + DENIED_ID + "*"))
    res = _read(ROOT_FX / "permission-protected" / "docs" / "draft.json")
    assert res == EX["resource"]["value"] or res["value"] == EX["resource"]["value"]
    assert res["revision"] == 2 and res["content_digest"] == EX["resource"]["content_digest"]
    adoc = _check_audit_chain(ROOT_FX)
    assert adoc["count"] == EX["audit"]["count"] == 8 and adoc["head_digest"] == EX["audit"]["head_digest"]
    assert adoc["audit_digest"] == EX["audit"]["audit_digest"]
    assert [e["action"] for e in adoc["entries"]] == EX["audit"]["actions"]
    rep = pr.verify(ROOT_FX)
    _validate("verify", rep)
    assert rep["state"] == "valid" and rep["valid"] is True and rep["stale"] is False and rep["issues"] == []
    assert rep["checks"] == EX["counts"]
    assert rep["verify_digest"] == digest({k: v for k, v in rep.items() if k != "verify_digest"})
    s = pr.show(ROOT_FX, CLASS_ID, at=VIEW_AT)
    _validate("show", s)
    assert s["effective_status"] == "approved" and s["request_digest"] == EX["class"]["request_digest"]
    assert s["show_digest"] == digest({k: v for k, v in s.items() if k != "show_digest"})
    tree = ast.parse(TEST_FILE.read_text(encoding="utf-8"))
    tests = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert len(tests) == 14, tests


# --------------------------------------------------------------------------- T02
def test_t02_request_explicit_pending_zero_protected_invalid_and_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "root"
    r = _seq(root, at=AT(0), targets=["docs/draft", "docs/notes"])
    _validate("request", r["request"])
    _validate("request_result", r)
    assert r["written"] is True and r["already"] is False and r["protected_touched"] is False
    assert r["status"] == "pending" and r["id"] == r["request"]["id"]
    req = r["request"]
    assert req["status"] == "pending" and req["decision"] is None and req["uses"] == [] and req["revoked"] is None
    assert req["requester"] == {"id": "agent:writer", "kind": "agent", "name": "agent:writer"}
    assert req["action"] == {"op": "write", "class": "draft_update", "targets": ["docs/draft", "docs/notes"], "payload_digest": None}
    assert req["reason"] == "更新草稿" and req["requested_scope"] == "once" and req["created_at"] == AT(0)
    assert len(req["history"]) == 1 and req["history"][0]["action"] == "request" and req["history"][0]["actor"] == req["requester"]
    assert req["history"][0]["seq"] == 1 and req["history"][0]["entry_digest"] == digest({k: v for k, v in req["history"][0].items() if k != "entry_digest"})
    assert req["request_digest"] == digest({k: v for k, v in req.items() if k != "request_digest"}) == r["request_digest"]
    assert req["id"] == "prq_" + digest({"schema": "nf-permission-request-id/1", "created_at": AT(0), "requester": req["requester"], "action": req["action"], "reason": req["reason"], "requested_scope": "once"})[:16]
    # pending request: zero protected resource write; only request + audit files exist
    assert _protected(root) == {}
    files = sorted(_tree(root))
    assert files == ["permission-audit/log.json", "permission-requests/%s.json" % r["id"]], files
    a = _check_audit_chain(root)
    assert len(a["entries"]) == 1
    e = a["entries"][0]
    assert e["action"] == "request" and e["actor"] == req["requester"] and e["at"] == AT(0) and e["reason"] == req["reason"]
    assert e["request_id"] == r["id"] and e["request_digest"] == req["request_digest"]
    assert e["grant_id"] is None and e["grant_digest"] is None and e["prev_digest"] == pr.ZERO and e["detail"] == "pending"
    assert e["action_class"] == "draft_update" and e["targets"] == ["docs/draft", "docs/notes"]
    assert pr.verify(root)["state"] == "valid"
    # payload digest commitment recorded
    rp = _seq(root, at=AT(1), reason="带摘要承诺", payload_digest="a" * 64)
    assert rp["request"]["action"]["payload_digest"] == "a" * 64
    assert _protected(root) == {}
    # invalid inputs: 001 zero write
    before = _tree(root)
    bad_kwargs = [
        {"agent": None}, {"agent": ""}, {"op": "delete"}, {"action_class": "Bad"}, {"action_class": "x"},
        {"targets": []}, {"targets": ["../escape"]}, {"targets": ["/etc/passwd"]}, {"targets": ["docs/*"]},
        {"targets": ["Docs/draft"]}, {"targets": ["docs/draft", "docs/draft"]}, {"targets": ["docs//draft"]},
        {"reason": ""}, {"reason": "x" * 1001}, {"scope": "always"}, {"scope": None},
        {"at": "2026-12-19 05:00:00"}, {"payload_digest": "xyz"},
    ]
    for bad in bad_kwargs:
        kw = {"agent": "agent:writer", "action_class": "draft_update", "targets": ["docs/draft"], "reason": "更新草稿", "scope": "once", "at": AT(2)}
        kw.update(bad)
        _raises("NF-PRM-001", lambda kw=kw: pr.request(root, **kw))
    _raises("NF-PRM-001", lambda: pr.request(root, agent="agent:writer", action_class="draft_update", targets=["docs/draft"], reason="x", scope="once", at=AT(3), payload_digest="z" * 63))
    assert _tree(root) == before
    assert _protected(root) == {}
    # idempotent same params/at → already, zero write
    first = _req(root, r["id"])["request_digest"]
    r2 = _seq(root, at=AT(0), targets=["docs/draft", "docs/notes"])
    assert r2["already"] is True and r2["written"] is False and r2["id"] == r["id"] and r2["request_digest"] == first
    assert _tree(root) == before and len(_audit_raw(root)["entries"]) == 2
    # different reason gets a new id
    r3 = _seq(root, at=AT(0), targets=["docs/draft", "docs/notes"], reason="另一个理由")
    assert r3["id"] != r["id"] and r3["written"] is True


# --------------------------------------------------------------------------- T03
def test_t03_pending_or_missing_request_execute_denied_zero_write_with_audit(tmp_path: Path) -> None:
    root = tmp_path / "root"
    r = _seq(root, at=AT(0), targets=["docs/draft", "docs/notes"])
    rid = r["id"]
    before = _tree(root)
    err = _raises("NF-PRM-007", lambda: pr.execute(root, rid, target="docs/draft", value={"text": "hack"}, by="agent:writer", at=AT(1)))
    assert err.result["detail"] == "pending" and err.result["written"] is False
    assert err.result["audit_entry"]["action"] == "execute_denied" and err.result["audit_entry"]["detail"] == "pending"
    assert _protected(root) == {}
    assert _req(root, rid)["status"] == "pending"
    h = _req(root, rid)["history"]
    assert len(h) == 2 and h[-1]["action"] == "execute_denied" and h[-1]["detail"] == "pending"
    assert h[-1]["actor"]["id"] == "agent:writer" and h[-1]["at"] == AT(1) and h[-1]["target"] == "docs/draft"
    a = _check_audit_chain(root)
    assert len(a["entries"]) == 2
    e = a["entries"][-1]
    assert e["action"] == "execute_denied" and e["actor"]["id"] == "agent:writer" and e["at"] == AT(1)
    assert e["request_id"] == rid and e["request_digest"] == _req(root, rid)["request_digest"]
    assert e["grant_id"] is None and e["grant_digest"] is None and e["reason"]
    assert pr.verify(root)["state"] == "valid"
    # unknown request id → 007 + audit with null request_digest, no request file created
    unknown = "prq_" + "0" * 16
    files_before = sorted(_tree(root))
    err2 = _raises("NF-PRM-007", lambda: pr.execute(root, unknown, target="docs/draft", value={"x": 1}, at=AT(2)))
    assert err2.result["detail"] == "request_not_found"
    assert _protected(root) == {}
    a2 = _check_audit_chain(root)
    e2 = a2["entries"][-1]
    assert e2["action"] == "execute_denied" and e2["request_id"] == unknown and e2["request_digest"] is None
    assert e2["grant_id"] is None and e2["grant_digest"] is None and e2["detail"] == "request_not_found"
    assert sorted(_tree(root)) == files_before  # only audit grew, no request file created
    assert not (root / "permission-requests" / (unknown + ".json")).exists()
    assert pr.verify(root)["state"] == "valid"
    # malformed id / unsafe target / bad value / missing value → 001 and NO audit append
    audit_n = len(_tree(root))
    before1 = _tree(root)
    _raises("NF-PRM-001", lambda: pr.execute(root, "not-an-id", target="docs/draft", value={"x": 1}, at=AT(3)))
    _raises("NF-PRM-001", lambda: pr.execute(root, rid, target="../escape", value={"x": 1}, at=AT(3)))
    _raises("NF-PRM-001", lambda: pr.execute(root, rid, target="docs/draft", value={"bad": 1.5}, at=AT(3)))
    _raises("NF-PRM-001", lambda: pr.execute(root, rid, target="docs/draft", at=AT(3)))
    _raises("NF-PRM-001", lambda: pr.execute(root, rid, target="docs/draft", value={"x": 1}, at=AT(3), action_class="BAD CLASS"))
    assert _tree(root) == before1 and len(_audit_raw(root)["entries"]) == 3


# --------------------------------------------------------------------------- T04
def test_t04_deny_human_gate_no_grant_and_execute_denied_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    r = _seq(root, at=AT(0))
    rid = r["id"]
    before = _tree(root)
    # gate failures → 005 zero write
    _raises("NF-PRM-005", lambda: pr.deny(root, rid, by="张三", reason="不批", at=AT(1)))
    _raises("NF-PRM-005", lambda: pr.deny(root, rid, confirm=True, by=None, reason="不批", at=AT(1)))
    _raises("NF-PRM-005", lambda: pr.deny(root, rid, confirm=True, by="ai-bot", reason="不批", at=AT(1)))
    _raises("NF-PRM-005", lambda: pr.deny(root, rid, confirm=True, by="agent:writer", reason="不批", at=AT(1)))
    _raises("NF-PRM-005", lambda: pr.deny(root, rid, confirm=True, by="张三", reason="  ", at=AT(1)))
    _raises("NF-PRM-005", lambda: pr.deny(root, rid, confirm=True, by={"id": "张三", "kind": "agent", "name": "张三"}, reason="不批", at=AT(1)))
    _raises("NF-PRM-005", lambda: pr.deny(root, rid, confirm=True, by="张三", reason="x" * 1001, at=AT(1)))
    assert _tree(root) == before
    assert _req(root, rid)["status"] == "pending"
    # valid human deny
    d = pr.deny(root, rid, confirm=True, by="张三", reason="未到发布窗口，驳回", at=AT(1))
    _validate("decision", d)
    assert d["action"] == "deny" and d["status"] == "denied" and d["written"] is True
    assert d["grant"] is None and d["grant_digest"] is None
    req = _req(root, rid)
    _validate("request", req)
    assert req["status"] == "denied" and req["decision"]["outcome"] == "denied"
    for k in ("scope", "class", "expires_at", "grant_id"):
        assert req["decision"][k] is None, k
    assert req["decision"]["allowed_targets"] == [] and req["decision"]["confirm"] is True
    assert req["decision"]["by"] == {"id": "张三", "kind": "human", "name": "张三"}
    assert req["uses"] == [] and len(req["history"]) == 2 and req["history"][-1]["action"] == "deny"
    # no grant file exists at all
    assert not list((root / pr.GRANTS_DIR).glob("*.json")) if (root / pr.GRANTS_DIR).exists() else True
    assert req["decision"]["grant_id"] is None
    a = _check_audit_chain(root)
    assert len(a["entries"]) == 2 and a["entries"][-1]["action"] == "deny"
    assert a["entries"][-1]["actor"]["kind"] == "human" and a["entries"][-1]["grant_id"] is None and a["entries"][-1]["grant_digest"] is None
    assert a["entries"][-1]["reason"] == "未到发布窗口，驳回"
    assert pr.verify(root)["state"] == "valid"
    # execute after deny → 007 denied, protected untouched, audit grows
    prot = _protected(root)
    err = _raises("NF-PRM-007", lambda: pr.execute(root, rid, target="docs/draft", value={"text": "x"}, at=AT(2)))
    assert err.result["detail"] == "denied" and _protected(root) == prot == {}
    assert _req(root, rid)["status"] == "denied" and len(_req(root, rid)["history"]) == 3
    a = _check_audit_chain(root)
    assert len(a["entries"]) == 3 and a["entries"][-1]["action"] == "execute_denied" and a["entries"][-1]["detail"] == "denied"
    assert pr.verify(root)["state"] == "valid"
    # cannot approve/deny again
    before2 = _tree(root)
    _raises("NF-PRM-006", lambda: pr.approve(root, rid, confirm=True, by="李四", reason="试试", at=AT(3)))
    _raises("NF-PRM-006", lambda: pr.deny(root, rid, confirm=True, by="李四", reason="again", at=AT(3)))
    assert _tree(root) == before2


# --------------------------------------------------------------------------- T05
def test_t05_human_by_self_approval_and_machine_identity_rejected_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    r = _seq(root, at=AT(0))
    rid = r["id"]
    base = _tree(root)
    attempts = [
        {"confirm": False, "by": "张三", "reason": "同意"},
        {"confirm": True, "by": None, "reason": "同意"},
        {"confirm": True, "by": "", "reason": "同意"},
        {"confirm": True, "by": "  ", "reason": "同意"},
        {"confirm": True, "by": "ai-bot", "reason": "同意"},
        {"confirm": True, "by": "agent:writer", "reason": "同意"},
        {"confirm": True, "by": "system:reviewer", "reason": "同意"},
        {"confirm": True, "by": "auto-approver", "reason": "同意"},
        {"confirm": True, "by": "gpt", "reason": "同意"},
        {"confirm": True, "by": {"id": "张三", "kind": "agent", "name": "张三"}, "reason": "同意"},
        {"confirm": True, "by": {"id": "张三", "kind": "human", "name": "ai-reviewer"}, "reason": "同意"},
        {"confirm": True, "by": {"id": "张三", "kind": "human", "name": "张三", "extra": 1}, "reason": "同意"},
        {"confirm": True, "by": "张三", "reason": ""},
        {"confirm": True, "by": "张三", "reason": None},
        {"confirm": True, "by": "张三", "reason": "x" * 1001},
    ]
    for kw in attempts:
        _raises("NF-PRM-005", lambda kw=kw: pr.approve(root, rid, at=AT(1), **kw))
    assert _tree(root) == base and _req(root, rid)["status"] == "pending"
    # human requester cannot approve/deny own request (self-approval)
    r2 = _seq(root, at=AT(2), agent={"id": "王五", "kind": "human", "name": "王五"}, reason="自己提交的申请")
    rid2 = r2["id"]
    assert r2["request"]["requester"] == {"id": "王五", "kind": "human", "name": "王五"}
    base2 = _tree(root)
    _raises("NF-PRM-005", lambda: pr.approve(root, rid2, confirm=True, by="王五", reason="自批", at=AT(3)))
    _raises("NF-PRM-005", lambda: pr.deny(root, rid2, confirm=True, by="王五", reason="自决", at=AT(3)))
    assert _tree(root) == base2 and _req(root, rid2)["status"] == "pending"
    # another named human can decide → human actor recorded in decision/history/audit
    a = pr.approve(root, rid2, confirm=True, by="张三", reason="同意王五的处理", at=AT(4))
    assert a["decision"]["by"] == {"id": "张三", "kind": "human", "name": "张三"} and a["decision"]["confirm"] is True
    req2 = _req(root, rid2)
    assert req2["status"] == "approved"
    assert req2["history"][-1]["actor"] == {"id": "张三", "kind": "human", "name": "张三"}
    adoc = _check_audit_chain(root)
    assert adoc["entries"][-1]["action"] == "approve" and adoc["entries"][-1]["actor"]["kind"] == "human"
    assert pr.verify(root)["state"] == "valid"


# --------------------------------------------------------------------------- T06
def test_t06_approve_once_execute_success_consumed_second_attempt_denied_zero_write(tmp_path: Path) -> None:
    root = tmp_path / "root"
    r = _seq(root, at=AT(0), targets=["docs/draft", "docs/notes"], reason="一次草稿更新")
    rid = r["id"]
    a = pr.approve(root, rid, confirm=True, by="张三", reason="同意一次", at=AT(1))
    _validate("decision", a)
    assert a["status"] == "approved" and a["action"] == "approve"
    dec = a["decision"]
    assert dec["outcome"] == "approved" and dec["scope"] == "once" and dec["class"] == "draft_update"
    assert dec["allowed_targets"] == ["docs/draft", "docs/notes"] and dec["expires_at"] is None
    gid = dec["grant_id"]
    g = _grant(root, gid)
    _validate("grant", g)
    assert g["scope"] == "once" and g["status"] == "active" and g["uses_count"] == 0 and g["last_used_at"] is None
    assert g["allowed_targets"] == ["docs/draft", "docs/notes"] and g["action_class"] == "draft_update"
    assert g["request_id"] == rid and g["request_fingerprint"] == pr._request_fingerprint(_req(root, rid))
    assert g["id"] == pr._grant_id_formula(rid, g["request_fingerprint"], "once", "draft_update", ["docs/draft", "docs/notes"], None, AT(1))
    assert g["approved_by"] == {"id": "张三", "kind": "human", "name": "张三"}
    req = _req(root, rid)
    _validate("request", req)
    assert req["status"] == "approved" and req["decision"] == dec and req["uses"] == []
    assert req["history"][-1]["action"] == "approve" and req["history"][-1]["grant_id"] == gid
    assert _protected(root) == {}
    assert pr.verify(root)["state"] == "valid"
    # first execute succeeds and writes the protected resource
    value = {"text": "hello", "n": 1}
    x = pr.execute(root, rid, target="docs/draft", value=value, by="agent:writer", at=AT(2))
    _validate("execute", x)
    pd = digest(value)
    assert x["executed"] is True and x["status"] == "used" and x["grant_status"] == "used"
    assert x["payload_digest"] == pd and x["use"]["payload_digest"] == pd and x["use"]["seq"] == 1
    assert x["use"]["resource_digest_before"] is None and x["use"]["resource_digest_after"] == x["resource_digest"]
    assert x["use"]["use_digest"] == digest({k: v for k, v in x["use"].items() if k != "use_digest"}) == x["use_digest"]
    res_path = root / "permission-protected" / "docs" / "draft.json"
    res = _read(res_path)
    _validate("resource", res)
    assert res["value"] == value and res["revision"] == 1 and res["target"] == "docs/draft"
    assert res["content_digest"] == x["resource_digest"] == digest({"schema": "nf-permission-resource-content/1", "target": "docs/draft", "value": value, "revision": 1, "updated_at": AT(2), "request_id": rid, "grant_id": gid})
    assert res_path.read_bytes() == canonical_bytes(res)
    assert not (root / "permission-protected" / "docs" / "notes.json").exists()
    g2 = _grant(root, gid)
    assert g2["status"] == "used" and g2["uses_count"] == 1 and g2["last_used_at"] == AT(2)
    req2 = _req(root, rid)
    assert req2["status"] == "used" and len(req2["uses"]) == 1 and req2["uses"][0] == x["use"]
    assert req2["history"][-1]["action"] == "execute_success" and req2["history"][-1]["use_digest"] == x["use_digest"]
    adoc = _check_audit_chain(root)
    last = adoc["entries"][-1]
    assert last["action"] == "execute_success" and last["actor"]["id"] == "agent:writer" and last["at"] == AT(2)
    assert last["request_digest"] == req2["request_digest"] and last["grant_digest"] == g2["grant_digest"]
    assert last["request_id"] == rid and last["grant_id"] == gid and last["reason"] and last["detail"] == x["use_digest"]
    assert pr.verify(root)["state"] == "valid"
    # second execute → denied used, protected resource bytes unchanged, audit + history recorded
    snap = res_path.read_bytes()
    n_audit = len(adoc["entries"])
    err = _raises("NF-PRM-007", lambda: pr.execute(root, rid, target="docs/draft", value={"text": "second"}, at=AT(3)))
    assert err.result["detail"] == "used" and err.result["written"] is False
    assert res_path.read_bytes() == snap and _protected(root) == _tree(root / pr.PROTECTED_DIR)
    assert _req(root, rid)["status"] == "used" and len(_req(root, rid)["uses"]) == 1
    assert _grant(root, gid)["status"] == "used" and _grant(root, gid)["uses_count"] == 1
    req3 = _req(root, rid)
    assert len(req3["history"]) == 4 and req3["history"][-1]["action"] == "execute_denied" and req3["history"][-1]["detail"] == "used"
    adoc2 = _check_audit_chain(root)
    assert len(adoc2["entries"]) == n_audit + 1 and adoc2["entries"][-1]["action"] == "execute_denied"
    assert adoc2["entries"][-1]["detail"] == "used" and adoc2["entries"][-1]["request_digest"] == req3["request_digest"]
    assert adoc2["entries"][-1]["grant_digest"] == _grant(root, gid)["grant_digest"]
    assert pr.verify(root)["state"] == "valid"


# --------------------------------------------------------------------------- T07
def test_t07_class_grant_limits_class_target_expiry(tmp_path: Path) -> None:
    root = tmp_path / "root"
    r = _seq(root, at=AT(0), scope="class", targets=["docs/draft", "docs/notes"], reason="这类草稿更新")
    rid = r["id"]
    base = _tree(root)
    _raises("NF-PRM-001", lambda: pr.approve(root, rid, confirm=True, by="李四", reason="同意", scope="class", at=AT(1)))
    _raises("NF-PRM-001", lambda: pr.approve(root, rid, confirm=True, by="李四", reason="同意", scope="class", expires_at=AT(1), at=AT(1)))
    _raises("NF-PRM-001", lambda: pr.approve(root, rid, confirm=True, by="李四", reason="同意", scope="class", expires_at="tomorrow", at=AT(1)))
    _raises("NF-PRM-006", lambda: pr.approve(root, rid, confirm=True, by="李四", reason="同意", scope="class", allowed_class="admin_write", expires_at=AT(60), at=AT(1)))
    _raises("NF-PRM-006", lambda: pr.approve(root, rid, confirm=True, by="李四", reason="同意", scope="class", allowed_targets=["docs/other"], expires_at=AT(60), at=AT(1)))
    _raises("NF-PRM-001", lambda: pr.approve(root, rid, confirm=True, by="李四", reason="同意", scope="class", allowed_targets=[], expires_at=AT(60), at=AT(1)))
    _raises("NF-PRM-001", lambda: pr.approve(root, rid, confirm=True, by="李四", reason="同意", scope="class", allowed_targets=["docs/draft", "docs/draft"], expires_at=AT(60), at=AT(1)))
    assert _tree(root) == base and _req(root, rid)["status"] == "pending"
    a = pr.approve(root, rid, confirm=True, by="李四", reason="只批 docs/draft，至 05:59Z", scope="class", allowed_targets=["docs/draft"], expires_at=AT(59), at=AT(1))
    dec = a["decision"]
    gid = dec["grant_id"]
    assert dec["scope"] == "class" and dec["allowed_targets"] == ["docs/draft"] and dec["expires_at"] == AT(59)
    g = _grant(root, gid)
    assert g["scope"] == "class" and g["status"] == "active" and g["allowed_targets"] == ["docs/draft"] and g["expires_at"] == AT(59)
    assert g["uses_count"] == 0 and g["last_used_at"] is None
    # target denied (was requested but not approved) → zero protected write
    _raises("NF-PRM-007", lambda: pr.execute(root, rid, target="docs/notes", value={"x": 1}, at=AT(2)))
    assert _protected(root) == {}
    assert _req(root, rid)["status"] == "approved" and _grant(root, gid)["uses_count"] == 0
    assert _audit_raw(root)["entries"][-1]["action"] == "execute_denied" and _audit_raw(root)["entries"][-1]["detail"] == "target_not_allowed"
    # class mismatch denied → zero write
    _raises("NF-PRM-007", lambda: pr.execute(root, rid, target="docs/draft", value={"x": 1}, action_class="admin_write", at=AT(3)))
    assert _protected(root) == {} and _grant(root, gid)["uses_count"] == 0
    assert _audit_raw(root)["entries"][-1]["detail"] == "class_mismatch"
    assert pr.verify(root)["state"] == "valid"
    # repeated success within class/allowed_targets/expiry
    x1 = pr.execute(root, rid, target="docs/draft", value={"text": "one"}, at=AT(4))
    assert x1["status"] == "approved" and x1["grant_status"] == "active" and x1["resource"]["revision"] == 1
    x2 = pr.execute(root, rid, target="docs/draft", value={"text": "two"}, action_class="draft_update", at=AT(5))
    _validate("execute", x2)
    assert x2["status"] == "approved" and x2["grant_status"] == "active" and x2["resource"]["revision"] == 2
    assert x2["use"]["seq"] == 2 and x2["use"]["resource_digest_before"] == x1["resource_digest"]
    g2 = _grant(root, gid)
    assert g2["status"] == "active" and g2["uses_count"] == 2 and g2["last_used_at"] == AT(5)
    req2 = _req(root, rid)
    assert req2["status"] == "approved" and len(req2["uses"]) == 2 and [u["seq"] for u in req2["uses"]] == [1, 2]
    assert pr.verify(root)["state"] == "valid"
    # expiry: execute at exact expires_at denied, resource unchanged, statuses marked expired
    res_path = root / "permission-protected" / "docs" / "draft.json"
    snap = res_path.read_bytes()
    err = _raises("NF-PRM-007", lambda: pr.execute(root, rid, target="docs/draft", value={"text": "late"}, at=AT(59)))
    assert err.result["detail"] == "expired" and res_path.read_bytes() == snap
    req3 = _req(root, rid)
    assert req3["status"] == "expired" and req3["uses"] == req2["uses"]
    g3 = _grant(root, gid)
    assert g3["status"] == "expired" and g3["uses_count"] == 2
    adoc = _check_audit_chain(root)
    assert adoc["entries"][-1]["action"] == "execute_denied" and adoc["entries"][-1]["detail"] == "expired"
    assert adoc["entries"][-1]["request_digest"] == req3["request_digest"] and adoc["entries"][-1]["grant_digest"] == g3["grant_digest"]
    assert pr.verify(root)["state"] == "valid"
    # after expiry stays denied, no writes, audit grows
    _raises("NF-PRM-007", lambda: pr.execute(root, rid, target="docs/draft", value={"text": "later"}, at=AT(58)))
    assert res_path.read_bytes() == snap and _req(root, rid)["status"] == "expired"
    assert _read(res_path)["value"] == {"text": "two"} and pr.verify(root)["state"] == "valid"


# --------------------------------------------------------------------------- T08
def test_t08_approval_cannot_widen_only_narrow_scope_class_targets(tmp_path: Path) -> None:
    root = tmp_path / "root"
    # once request: cannot be widened to class; can narrow targets
    r = _seq(root, at=AT(0), targets=["docs/a", "docs/b"], scope="once", reason="一次更新 a/b")
    rid = r["id"]
    base = _tree(root)
    _raises("NF-PRM-006", lambda: pr.approve(root, rid, confirm=True, by="张三", reason="放宽", scope="class", at=AT(1)))
    _raises("NF-PRM-006", lambda: pr.approve(root, rid, confirm=True, by="张三", reason="放宽", scope="class", expires_at=AT(50), at=AT(1)))
    _raises("NF-PRM-001", lambda: pr.approve(root, rid, confirm=True, by="张三", reason="坏范围", scope="always", at=AT(1)))
    _raises("NF-PRM-006", lambda: pr.approve(root, rid, confirm=True, by="张三", reason="换类", allowed_class="content_write", at=AT(1)))
    _raises("NF-PRM-006", lambda: pr.approve(root, rid, confirm=True, by="张三", reason="多批对象", allowed_targets=["docs/a", "docs/c"], at=AT(1)))
    _raises("NF-PRM-001", lambda: pr.approve(root, rid, confirm=True, by="张三", reason="非法对象", allowed_targets=["../docs/a"], at=AT(1)))
    _raises("NF-PRM-001", lambda: pr.approve(root, rid, confirm=True, by="张三", reason="重复对象", allowed_targets=["docs/a", "docs/a"], at=AT(1)))
    assert _tree(root) == base and _req(root, rid)["status"] == "pending"
    a = pr.approve(root, rid, confirm=True, by="张三", reason="只批 docs/a", scope="once", allowed_targets=["docs/a"], at=AT(2))
    assert a["decision"]["scope"] == "once" and a["decision"]["allowed_targets"] == ["docs/a"]
    assert a["grant"]["allowed_targets"] == ["docs/a"]
    _raises("NF-PRM-007", lambda: pr.execute(root, rid, target="docs/b", value={"x": 1}, at=AT(3)))
    assert _protected(root) == {} and _audit_raw(root)["entries"][-1]["detail"] == "target_not_allowed"
    x = pr.execute(root, rid, target="docs/a", value={"x": 1}, at=AT(4))
    assert x["status"] == "used" and _protected(root) == {"docs/a.json": hashlib.sha256((root / "permission-protected" / "docs" / "a.json").read_bytes()).hexdigest()}
    _raises("NF-PRM-007", lambda: pr.execute(root, rid, target="docs/a", value={"x": 2}, at=AT(5)))
    assert pr.verify(root)["state"] == "valid"
    # class request: scope may be narrowed to once (no expiry required); class stays limited
    r2 = _seq(root, at=AT(6), targets=["docs/lib", "docs/api"], scope="class", reason="这类库文档更新")
    a2 = pr.approve(root, r2["id"], confirm=True, by="李四", reason="缩窄为一次", scope="once", at=AT(7))
    assert a2["decision"]["scope"] == "once" and a2["grant"]["scope"] == "once" and a2["grant"]["expires_at"] is None
    x2 = pr.execute(root, r2["id"], target="docs/lib", value={"v": 1}, at=AT(8))
    assert x2["status"] == "used" and x2["grant_status"] == "used"
    _raises("NF-PRM-007", lambda: pr.execute(root, r2["id"], target="docs/api", value={"v": 1}, at=AT(9)))
    assert pr.verify(root)["state"] == "valid"
    # class request keeping class: explicit allowed subset + expiry; allowed_class equal allowed
    r3 = _seq(root, at=AT(10), targets=["docs/x", "docs/y"], scope="class", reason="这类 x/y 更新")
    a3 = pr.approve(root, r3["id"], confirm=True, by="李四", reason="只批 docs/y", scope="class", allowed_targets=["docs/y"], allowed_class="draft_update", expires_at=AT(50), at=AT(11))
    assert a3["grant"]["scope"] == "class" and a3["grant"]["allowed_targets"] == ["docs/y"]
    x3 = pr.execute(root, r3["id"], target="docs/y", value={"y": 1}, at=AT(12))
    assert x3["status"] == "approved" and x3["grant_status"] == "active"
    _raises("NF-PRM-007", lambda: pr.execute(root, r3["id"], target="docs/x", value={"x": 1}, at=AT(13)))
    assert _audit_raw(root)["entries"][-1]["detail"] == "target_not_allowed"
    assert not (root / "permission-protected" / "docs" / "x.json").exists()
    assert pr.verify(root)["state"] == "valid"


# --------------------------------------------------------------------------- T09
def test_t09_expiry_effective_status_once_expiry_and_window_rejections(tmp_path: Path) -> None:
    root = tmp_path / "root"
    # once with optional expiry: before expiry allowed and consumed
    r1 = _seq(root, at=AT(0), targets=["docs/a"], scope="once", reason="限时一次")
    a1 = pr.approve(root, r1["id"], confirm=True, by="张三", reason="限时到 05:20", expires_at=AT(20), at=AT(1))
    assert a1["grant"]["scope"] == "once" and a1["grant"]["expires_at"] == AT(20)
    x1 = pr.execute(root, r1["id"], target="docs/a", value={"a": 1}, at=AT(19))
    assert x1["status"] == "used" and x1["grant_status"] == "used"
    assert _read(root / "permission-protected" / "docs" / "a.json")["value"] == {"a": 1}
    # once with expiry: execute at expiry → denied expired, resource untouched, statuses expired
    r2 = _seq(root, at=AT(2), targets=["docs/b"], scope="once", reason="限时一次 b")
    a2 = pr.approve(root, r2["id"], confirm=True, by="张三", reason="限时到 05:21", expires_at=AT(21), at=AT(3))
    _raises("NF-PRM-006", lambda: pr.approve(root, r2["id"], confirm=True, by="张三", reason="x", expires_at=AT(30), at=AT(3)))
    _raises("NF-PRM-007", lambda: pr.execute(root, r2["id"], target="docs/b", value={"b": 1}, at=AT(21)))
    assert not (root / "permission-protected" / "docs" / "b.json").exists()
    assert _req(root, r2["id"])["status"] == "expired" and _grant(root, a2["grant"]["id"])["status"] == "expired"
    assert _audit_raw(root)["entries"][-1]["action"] == "execute_denied" and _audit_raw(root)["entries"][-1]["detail"] == "expired"
    assert pr.verify(root)["state"] == "valid"
    # effective_status in show is time-based without mutating disk
    r3 = _seq(root, at=AT(4), targets=["docs/c"], scope="class", reason="看有效期")
    a3 = pr.approve(root, r3["id"], confirm=True, by="李四", reason="有效到 05:50", scope="class", expires_at=AT(50), at=AT(5))
    rid3 = r3["id"]
    before = _tree(root)
    s_before = pr.show(root, rid3, at=AT(49))
    _validate("show", s_before)
    assert s_before["effective_status"] == "approved" and s_before["expires_at"] == AT(50)
    s_at = pr.show(root, rid3, at=AT(50))
    _validate("show", s_at)
    assert s_at["effective_status"] == "expired" and s_at["request"]["status"] == "approved" and s_at["grant"]["status"] == "active"
    s_after = pr.show(root, rid3, at=AT(55))
    assert s_after["effective_status"] == "expired"
    assert _tree(root) == before  # show is read-only
    assert s_before["show_digest"] == digest({k: v for k, v in s_before.items() if k != "show_digest"})
    assert pr.verify(root)["state"] == "valid"
    # execute at expiry → expired; before expiry still works on fresh request
    _raises("NF-PRM-007", lambda: pr.execute(root, rid3, target="docs/c", value={"c": 1}, at=AT(50)))
    assert _req(root, rid3)["status"] == "expired" and _grant(root, a3["grant"]["id"])["status"] == "expired"
    assert not (root / "permission-protected" / "docs" / "c.json").exists()
    r4 = _seq(root, at=AT(6), targets=["docs/d"], scope="once", reason="批准前不能执行")
    a4 = pr.approve(root, r4["id"], confirm=True, by="张三", reason="批准于 05:12", at=AT(12))
    err = _raises("NF-PRM-007", lambda: pr.execute(root, r4["id"], target="docs/d", value={"d": 1}, at=AT(11)))
    assert err.result["detail"] == "before_approval"
    assert not (root / "permission-protected" / "docs" / "d.json").exists()
    assert _req(root, r4["id"])["status"] == "approved"
    assert pr.verify(root)["state"] == "valid"


# --------------------------------------------------------------------------- T10
def test_t10_revoke_pending_rejected_approved_revoked_history_preserved_execute_denied(tmp_path: Path) -> None:
    root = tmp_path / "root"
    r = _seq(root, at=AT(0), scope="class", targets=["docs/a", "docs/b"], reason="更新 a/b")
    rid = r["id"]
    _raises("NF-PRM-006", lambda: pr.revoke(root, rid, by="张三", reason="还没批", at=AT(1)))
    a = pr.approve(root, rid, confirm=True, by="李四", reason="同意", scope="class", expires_at=AT(50), at=AT(2))
    gid = a["grant"]["id"]
    x1 = pr.execute(root, rid, target="docs/a", value={"n": 1}, at=AT(3))
    snap = (root / "permission-protected" / "docs" / "a.json").read_bytes()
    _raises("NF-PRM-001", lambda: pr.revoke(root, rid, by="张三", reason="", at=AT(4)))
    _raises("NF-PRM-001", lambda: pr.revoke(root, rid, by="张三", reason="x", at=AT(1)))
    v = pr.revoke(root, rid, by="张三", reason="立即收回授权", at=AT(4))
    _validate("decision", v)
    assert v["action"] == "revoke" and v["status"] == "revoked" and v["grant"]["status"] == "revoked"
    req = _req(root, rid)
    _validate("request", req)
    assert req["status"] == "revoked" and req["revoked"] == {"by": {"id": "张三", "kind": "agent", "name": "张三"}, "at": AT(4), "reason": "立即收回授权"}
    assert req["uses"] == [x1["use"]] and len(req["history"]) == 4 and req["history"][-1]["action"] == "revoke"
    g = _grant(root, gid)
    assert g["status"] == "revoked" and g["uses_count"] == 1
    adoc = _check_audit_chain(root)
    assert adoc["entries"][-1]["action"] == "revoke" and adoc["entries"][-1]["request_digest"] == req["request_digest"]
    assert adoc["entries"][-1]["reason"] == "立即收回授权"
    assert pr.verify(root)["state"] == "valid"
    # execute after revoke → denied, protected bytes unchanged, audit grows
    n = len(adoc["entries"])
    err = _raises("NF-PRM-007", lambda: pr.execute(root, rid, target="docs/a", value={"n": 2}, at=AT(5)))
    assert err.result["detail"] == "revoked"
    assert (root / "permission-protected" / "docs" / "a.json").read_bytes() == snap
    assert not (root / "permission-protected" / "docs" / "b.json").exists()
    assert _req(root, rid)["status"] == "revoked" and _grant(root, gid)["status"] == "revoked"
    adoc2 = _check_audit_chain(root)
    assert len(adoc2["entries"]) == n + 1 and adoc2["entries"][-1]["action"] == "execute_denied" and adoc2["entries"][-1]["detail"] == "revoked"
    assert pr.verify(root)["state"] == "valid"
    # no re-decision after revoke
    base = _tree(root)
    _raises("NF-PRM-006", lambda: pr.revoke(root, rid, by="张三", reason="again", at=AT(6)))
    _raises("NF-PRM-006", lambda: pr.approve(root, rid, confirm=True, by="张三", reason="again", at=AT(6)))
    _raises("NF-PRM-006", lambda: pr.deny(root, rid, confirm=True, by="张三", reason="again", at=AT(6)))
    assert _tree(root) == base
    s = pr.show(root, rid, at=AT(7))
    assert s["effective_status"] == "revoked" and s["grant"]["status"] == "revoked" and s["request"]["revoked"]["at"] == AT(4)


# --------------------------------------------------------------------------- T11
def test_t11_audit_every_request_decision_use_and_denial_with_actor_reason_digests(tmp_path: Path) -> None:
    root = tmp_path / "root"
    # once: request → approve → execute_success → execute_denied(used)
    p1 = _seq(root, at=AT(0), targets=["docs/a"], reason="一次 a")
    id1 = p1["id"]
    pr.approve(root, id1, confirm=True, by="张三", reason="同意一次", at=AT(1))
    pr.execute(root, id1, target="docs/a", value={"v": 1}, at=AT(2))
    _raises("NF-PRM-007", lambda: pr.execute(root, id1, target="docs/a", value={"v": 2}, at=AT(3)))
    # class: request → approve → execute_denied(target_not_allowed) → execute_success
    p2 = _seq(root, at=AT(4), scope="class", targets=["docs/a", "docs/b"], reason="这类 a/b")
    id2 = p2["id"]
    pr.approve(root, id2, confirm=True, by="李四", reason="只批 a", scope="class", allowed_targets=["docs/a"], expires_at=AT(50), at=AT(5))
    _raises("NF-PRM-007", lambda: pr.execute(root, id2, target="docs/b", value={"v": 3}, at=AT(6)))
    pr.execute(root, id2, target="docs/a", value={"v": 4}, at=AT(7))
    # deny: request → deny → execute_denied(denied)
    p3 = _seq(root, at=AT(8), targets=["docs/c"], reason="一次 c")
    id3 = p3["id"]
    pr.deny(root, id3, confirm=True, by="张三", reason="不批准 c", at=AT(9))
    _raises("NF-PRM-007", lambda: pr.execute(root, id3, target="docs/c", value={"v": 5}, at=AT(10)))
    # revoke: request → approve → revoke → execute_denied(revoked)
    p4 = _seq(root, at=AT(11), targets=["docs/d"], reason="一次 d")
    id4 = p4["id"]
    pr.approve(root, id4, confirm=True, by="李四", reason="同意 d", at=AT(12))
    pr.revoke(root, id4, by="李四", reason="收回 d", at=AT(13))
    _raises("NF-PRM-007", lambda: pr.execute(root, id4, target="docs/d", value={"v": 6}, at=AT(14)))
    # unknown request
    _raises("NF-PRM-007", lambda: pr.execute(root, "prq_" + "a" * 16, target="docs/e", value={"v": 7}, at=AT(15)))
    version = pr.verify(root)
    assert version["state"] == "valid" and version["checks"]["requests"] == 4 and version["checks"]["grants"] == 3
    view = pr.audit_log(root)
    _validate("audit_view", view)
    entries = view["entries"]
    assert view["count"] == view["total_count"] == len(entries) == version["checks"]["audit_entries"]
    assert view["view_digest"] == digest({k: v for k, v in view.items() if k != "view_digest"})
    assert view["audit_digest"] == _audit_raw(root)["audit_digest"] == version["audit_digest"]
    assert view["head_digest"] == _audit_raw(root)["head_digest"] == entries[-1]["entry_digest"]
    actions = [e["action"] for e in entries]
    for need in ("request", "approve", "deny", "revoke", "execute_success", "execute_denied"):
        assert need in actions, need
    _check_audit_chain(root)
    prev = pr.ZERO
    for i, e in enumerate(entries):
        assert e["seq"] == i + 1 and e["prev_digest"] == prev
        assert e["entry_digest"] == digest({k: v for k, v in e.items() if k != "entry_digest"})
        prev = e["entry_digest"]
        assert e["actor"]["id"] and e["actor"]["kind"] in ("agent", "human", "tool", "system")
        assert e["at"] and e["reason"]
        assert e["request_id"].startswith("prq_") and "request_digest" in e and "grant_id" in e and "grant_digest" in e
        if e["action"] in ("approve", "deny"):
            assert e["actor"]["kind"] == "human"
        if e["action"] == "execute_success":
            assert e["grant_id"] and e["grant_digest"] and e["request_digest"]
        if e["action"] == "execute_denied" and e["request_id"] == "prq_" + "a" * 16:
            assert e["request_digest"] is None and e["grant_digest"] is None and e["detail"] == "request_not_found"
        if e["action"] == "deny":
            assert e["grant_id"] is None and e["grant_digest"] is None
    for rid in (id1, id2, id3, id4):
        f = pr.audit_log(root, request_id=rid)
        _validate("audit_view", f)
        assert f["filter_request"] == rid and f["count"] == len(f["entries"]) and f["total_count"] == len(entries)
        assert all(e["request_id"] == rid for e in f["entries"])
        assert f["view_digest"] == digest({k: v for k, v in f.items() if k != "view_digest"})
    _raises("NF-PRM-001", lambda: pr.audit_log(root, request_id="not-an-id"))
    # verify audit view does not mutate
    before = _tree(root)
    pr.audit_log(root, request_id=id1)
    assert _tree(root) == before


# --------------------------------------------------------------------------- T12
def test_t12_tamper_invalid_003_stale_004_zero_write(tmp_path: Path) -> None:
    base_rep = pr.verify(ROOT_FX)
    assert base_rep["state"] == "valid"
    # 1 tamper request reason (no re-sign)
    root = _copy_root(tmp_path, "r1")
    rp = root / "permission-requests" / (CLASS_ID + ".json")
    orig = rp.read_bytes()
    doc = loads_strict(orig)
    doc["reason"] = "被改的理由"
    _put(rp, doc)
    rep = pr.verify(root)
    assert rep["state"] == "invalid" and rep["valid"] is False and rep["stale"] is False
    assert {i["code"] for i in rep["issues"]} & {"request_id_mismatch", "request_digest_mismatch"}
    before = _tree(root)
    _raises("NF-PRM-003", lambda: pr.show(root, CLASS_ID))
    _raises("NF-PRM-003", lambda: pr.execute(root, CLASS_ID, target="docs/draft", value={"hack": 1}, at=AT(10)))
    _raises("NF-PRM-003", lambda: pr.approve(root, CLASS_ID, confirm=True, by="张三", reason="x", at=AT(10)))
    _raises("NF-PRM-003", lambda: pr.audit_log(root))
    assert _tree(root) == before  # no repair, no write
    rp.write_bytes(orig)
    assert pr.verify(root)["state"] == "valid"
    # 2 tamper request reason + re-sign request_digest only → still invalid (id/fingerprint/grant binding mismatch)
    doc = loads_strict(orig)
    doc["reason"] = "重签理由"
    _seal_request(doc)
    _put(rp, doc)
    rep = pr.verify(root)
    assert rep["state"] == "invalid"
    codes = {i["code"] for i in rep["issues"]}
    assert "request_id_mismatch" in codes or "grant_binding_mismatch" in codes

    # 3 tamper grant allowed_targets add unrequested target + re-sign grant → invalid (widened/binding/id/audit digest)
    root = _copy_root(tmp_path, "r2")
    gp = root / "permission-grants" / (CLASS_GRANT + ".json")
    gorig = gp.read_bytes()
    g = loads_strict(gorig)
    g["allowed_targets"] = ["docs/draft", "docs/notes"]
    _seal_grant(g)
    _put(gp, g)
    rep = pr.verify(root)
    assert rep["state"] == "invalid"
    codes = {i["code"] for i in rep["issues"]}
    assert "grant_binding_mismatch" in codes and ("grant_widened_targets" in codes or "grant_id_mismatch" in codes)
    assert _tree(root)["permission-protected/docs/draft.json"] == hashlib.sha256((ROOT_FX / "permission-protected" / "docs" / "draft.json").read_bytes()).hexdigest()
    gp.write_bytes(gorig)

    # 4 tamper grant expires_at extend + re-sign → invalid
    g = loads_strict(gorig)
    g["expires_at"] = "2030-01-01T00:00:00Z"
    _seal_grant(g)
    _put(gp, g)
    assert pr.verify(root)["state"] == "invalid"
    assert {i["code"] for i in pr.verify(root)["issues"]} & {"grant_binding_mismatch", "grant_id_mismatch", "audit_grant_digest_mismatch"}
    gp.write_bytes(gorig)

    # 5 tamper grant scope once→class on used once grant + re-sign → invalid
    gp_once = root / "permission-grants" / (ONCE_GRANT + ".json")
    gorig_once = gp_once.read_bytes()
    g = copy.deepcopy(_grant(root, ONCE_GRANT))
    g["scope"] = "class"
    g["expires_at"] = AT(59)
    _seal_grant(g)
    _put(gp_once, g)
    assert pr.verify(root)["state"] == "invalid"
    gp_once.write_bytes(gorig_once)
    assert pr.verify(root)["state"] == "valid"

    # 6 tamper audit entry reason (no re-sign), then fully re-chain → history mismatch still invalid
    root = _copy_root(tmp_path, "r3")
    ap = root / "permission-audit" / "log.json"
    aorig = ap.read_bytes()
    adoc = loads_strict(aorig)
    adoc["entries"][1]["reason"] = "tampered"
    _put(ap, adoc)
    rep = pr.verify(root)
    assert rep["state"] == "invalid" and {i["code"] for i in rep["issues"]} & {"audit_entry_digest_mismatch", "audit_digest_mismatch"}
    adoc = loads_strict(aorig)
    adoc["entries"][1]["reason"] = "tampered and resealed"
    _seal_audit(adoc)
    _put(ap, adoc)
    rep = pr.verify(root)
    assert rep["state"] == "invalid" and "audit_history_mismatch" in {i["code"] for i in rep["issues"]}
    ap.write_bytes(aorig)
    assert pr.verify(root)["state"] == "valid"

    # 7 tamper audit digest only
    adoc = loads_strict(aorig)
    adoc["audit_digest"] = "0" * 64
    _put(ap, adoc)
    assert "audit_digest_mismatch" in {i["code"] for i in pr.verify(root)["issues"]}
    ap.write_bytes(aorig)

    # 8 tamper resource value (no re-sign) + execute rejected 003 zero write
    root = _copy_root(tmp_path, "r4")
    resp = root / "permission-protected" / "docs" / "draft.json"
    norig = resp.read_bytes()
    nd = loads_strict(norig)
    nd["value"] = {"hacked": True}
    _put(resp, nd)
    rep = pr.verify(root)
    assert rep["state"] == "invalid" and "resource_digest_mismatch" in {i["code"] for i in rep["issues"]}
    before = _tree(root)
    err = _raises("NF-PRM-003", lambda: pr.execute(root, CLASS_ID, target="docs/draft", value={"x": 1}, at=AT(10)))
    assert _tree(root) == before
    _raises("NF-PRM-003", lambda: pr.show(root, CLASS_ID))
    resp.write_bytes(norig)

    # 9 delete resource file → invalid resource_missing; execute 003 zero write (does not recreate)
    resp.unlink()
    rep = pr.verify(root)
    assert rep["state"] == "invalid" and "resource_missing" in {i["code"] for i in rep["issues"]}
    before = _tree(root)
    _raises("NF-PRM-003", lambda: pr.execute(root, CLASS_ID, target="docs/draft", value={"x": 1}, at=AT(10)))
    assert _tree(root) == before and not resp.exists()
    resp.write_bytes(norig)

    # 10 tamper decision expires_at (class request) + re-sign request_digest → invalid binding
    root = _copy_root(tmp_path, "r5")
    rp = root / "permission-requests" / (CLASS_ID + ".json")
    orig = rp.read_bytes()
    doc = loads_strict(orig)
    doc["decision"]["expires_at"] = "2030-01-01T00:00:00Z"
    _seal_request(doc)
    _put(rp, doc)
    rep = pr.verify(root)
    assert rep["state"] == "invalid"
    assert {i["code"] for i in rep["issues"]} & {"grant_binding_mismatch", "grant_id_mismatch", "audit_request_digest_mismatch", "audit_history_mismatch"}
    _raises("NF-PRM-003", lambda: pr.show(root, CLASS_ID))

    # 11 stale --expect-digest → 004 zero write; verify reports stale
    root = _copy_root(tmp_path, "r6")
    rep = pr.verify(root, CLASS_ID, expect_digest="0" * 64)
    _validate("verify", rep)
    assert rep["state"] == "stale" and rep["valid"] is False and rep["stale"] is True
    assert rep["issues"][0]["code"] == "expected_digest_mismatch"
    before = _tree(root)
    _raises("NF-PRM-004", lambda: pr.show(root, CLASS_ID, expect_digest="0" * 64))
    _raises("NF-PRM-004", lambda: pr.execute(root, CLASS_ID, target="docs/draft", value={"x": 1}, at=AT(10), expect_digest="0" * 64))
    _raises("NF-PRM-004", lambda: pr.approve(root, CLASS_ID, confirm=True, by="张三", reason="x", at=AT(10), expect_digest="0" * 64))
    assert _tree(root) == before
    # stale on pending request for approve/execute — zero write incl audit and protected
    root2 = tmp_path / "r7"
    r = _seq(root2, at=AT(0))
    snap = _tree(root2)
    _raises("NF-PRM-004", lambda: pr.approve(root2, r["id"], confirm=True, by="张三", reason="x", at=AT(1), expect_digest="0" * 64))
    _raises("NF-PRM-004", lambda: pr.execute(root2, r["id"], target="docs/draft", value={"x": 1}, at=AT(1), expect_digest="0" * 64))
    _raises("NF-PRM-004", lambda: pr.show(root2, r["id"], expect_digest="0" * 64))
    assert _tree(root2) == snap and _protected(root2) == {}
    # verify unknown target → 002
    _raises("NF-PRM-002", lambda: pr.verify(root, "prq_" + "f" * 16))


# --------------------------------------------------------------------------- T13
def test_t13_cli_envelopes_human_help_root_positions_errors(tmp_path: Path) -> None:
    root = tmp_path / "root"
    # in-process envelopes through nf_app.cli.main
    res = _cli(root, "request", "--agent", "agent:writer", "--op", "write", "--class", "draft_update",
               "--target", "docs/draft", "--target", "docs/notes", "--reason", "更新草稿", "--scope", "once", "--at", AT(0))
    out = _ok(res)
    _validate("request_result", out)
    rid = out["id"]
    assert out["status"] == "pending" and out["written"] is True and out["protected_touched"] is False
    assert _protected(root) == {}
    # invalid CLI input → NF-PRM-001 exit 1
    bad = _cli(root, "request", "--agent", "agent:writer", "--op", "write", "--class", "draft_update", "--target", "../escape", "--reason", "x", "--scope", "once", "--at", AT(0))
    env = bad.envelope()
    _err(bad, "NF-PRM-001")
    assert env["error"]["fix"]
    # show pending human output
    h = _cli(root, "show", rid, human=True, root_last=True)
    assert h.returncode == 0 and "permission show" in h.stdout and "pending" in h.stdout, h.stdout[:400]
    # approve gate via CLI → 005
    _err(_cli(root, "approve", rid, "--by", "ai-bot", "--reason", "同意", "--at", AT(1)), "NF-PRM-005")
    _err(_cli(root, "approve", rid, "--confirm", "--by", "ai-bot", "--reason", "同意", "--at", AT(1)), "NF-PRM-005")
    _err(_cli(root, "approve", rid, "--confirm", "--by", "张三", "--reason", "同意", "--scope", "class", "--expires-at", AT(5), "--at", AT(5)), "NF-PRM-006")
    assert _req(root, rid)["status"] == "pending"
    # approve via CLI with --json after subcommand and --root last
    env = _run_argv(["permission", "approve", "--json", rid, "--confirm", "--by", "张三", "--reason", "同意一次", "--at", AT(1), "--expect-digest", out["request_digest"], "--root", str(root)])
    appr = _ok(env)
    _validate("decision", appr)
    assert appr["status"] == "approved" and appr["grant"]["scope"] == "once"
    # execute via CLI human (needs grant class / target)
    ex = _cli(root, "execute", rid, "--target", "docs/draft", "--value", '{"text":"via cli"}', "--by", "agent:writer", "--at", AT(2))
    exo = _ok(ex)
    _validate("execute", exo)
    assert exo["executed"] is True and exo["status"] == "used"
    # second execute via CLI → 007 detail used, exit 1
    e2 = _err(_cli(root, "execute", rid, "--target", "docs/draft", "--value", '{"text":"again"}', "--at", AT(3)), "NF-PRM-007")
    assert e2["result"]["detail"] == "used"
    assert _read(root / "permission-protected" / "docs" / "draft.json")["value"] == {"text": "via cli"}
    # --value invalid JSON / float → 001
    _err(_cli(root, "execute", rid, "--target", "docs/draft", "--value", "{bad", "--at", AT(4)), "NF-PRM-001")
    _err(_cli(root, "execute", rid, "--target", "docs/draft", "--value", '{"n":1.5}', "--at", AT(4)), "NF-PRM-001")
    # show/list/audit/verify via CLI + schemas
    sh = _ok(_cli(root, "show", rid, "--at", AT(4)))
    _validate("show", sh)
    li = _ok(_cli(root, "list"))
    _validate("list", li)
    assert li["count"] == 1 and li["requests"][0]["id"] == rid and li["requests"][0]["status"] == "used"
    au = _ok(_cli(root, "audit", "--request", rid))
    _validate("audit_view", au)
    assert [e["action"] for e in au["entries"]] == ["request", "approve", "execute_success", "execute_denied"]
    vr = _ok(_cli(root, "verify", rid))
    _validate("verify", vr)
    assert vr["state"] == "valid" and vr["request_digest"] == _req(root, rid)["request_digest"]
    # unknown request → 002 exit 2
    _err(_cli(root, "show", "prq_" + "f" * 16), "NF-PRM-002")
    _err(_cli(root, "verify", "prq_" + "f" * 16), "NF-PRM-002")
    # stale verify → 004 exit 3
    stale = _err(_cli(root, "verify", rid, "--expect-digest", "0" * 64), "NF-PRM-004")
    assert stale["result"]["state"] == "stale"
    # tampered verify → 003 exit 3
    rp = root / "permission-requests" / (rid + ".json")
    orig = rp.read_bytes()
    doc = loads_strict(orig)
    doc["reason"] = "x"
    _put(rp, doc)
    tam = _err(_cli(root, "verify", rid), "NF-PRM-003")
    assert tam["result"]["state"] == "invalid"
    rp.write_bytes(orig)
    # deny + revoke + list via CLI on a second request
    r2 = _ok(_cli(root, "request", "--agent", "agent:writer", "--op", "write", "--class", "content_write", "--target", "docs/a", "--reason", "一次", "--scope", "once", "--at", AT(10)))
    _ok(_cli(root, "deny", r2["id"], "--confirm", "--by", "张三", "--reason", "不批", "--at", AT(11)))
    r3 = _ok(_cli(root, "request", "--agent", "agent:writer", "--op", "write", "--class", "content_write", "--target", "docs/b", "--reason", "一次", "--scope", "once", "--at", AT(12)))
    _ok(_cli(root, "approve", r3["id"], "--confirm", "--by", "张三", "--reason", "同意", "--at", AT(13)))
    rv = _ok(_cli(root, "revoke", r3["id"], "--by", "张三", "--reason", "收回", "--at", AT(14)))
    _validate("decision", rv)
    assert rv["status"] == "revoked" and rv["grant"]["status"] == "revoked"
    assert _ok(_cli(root, "verify"))["state"] == "valid"
    # real subprocess CLI: JSON envelope, human, exit codes, root positions
    sub = run_cli("--json", "permission", "request", "--root", str(root), "--agent", "agent:sub", "--op", "write",
                  "--class", "draft_update", "--target", "docs/sub", "--reason", "子进程申请", "--scope", "once", "--at", AT(20))
    senv = sub.envelope()
    assert senv["ok"] is True and senv["result"]["status"] == "pending"
    sid = senv["result"]["id"]
    suba = run_cli("permission", "approve", "--json", sid, "--confirm", "--by", "张三", "--reason", "同意", "--at", AT(21), "--root", str(root))
    assert suba.envelope()["result"]["status"] == "approved"
    sube = run_cli("--json", "permission", "execute", "--root", str(root), sid, "--target", "docs/sub", "--value", '{"ok":true}', "--at", AT(22))
    assert sube.envelope()["result"]["executed"] is True
    subh = run_cli("permission", "show", sid, "--root", str(root), "--at", AT(23))
    assert subh.returncode == 0 and "permission show" in subh.stdout and "used" in subh.stdout, subh.stdout[:300]
    subbad = run_cli("--json", "permission", "request", "--root", str(root), "--agent", "agent:sub", "--op", "write", "--class", "draft_update", "--target", "/abs", "--reason", "x", "--scope", "once")
    assert subbad.returncode == CODES["NF-PRM-001"]["exit"] and subbad.envelope()["error"]["code"] == "NF-PRM-001"
    # in-process human approve/execute outputs
    r4 = _ok(_cli(root, "request", "--agent", "agent:h", "--op", "write", "--class", "draft_update", "--target", "docs/h", "--reason", "人类输出", "--scope", "once", "--at", AT(30)))
    ha = _cli(root, "approve", r4["id"], "--confirm", "--by", "张三", "--reason", "同意", "--at", AT(31), human=True, root_last=True)
    assert ha.returncode == 0 and "permission approve" in ha.stdout, ha.stdout[:300]
    he = _cli(root, "execute", r4["id"], "--target", "docs/h", "--value", '{"h":1}', "--at", AT(32), human=True)
    assert he.returncode == 0 and "permission execute" in he.stdout and "written" in he.stdout, he.stdout[:300]


# --------------------------------------------------------------------------- T14
def test_t14_idempotent_show_list_invalid_perf_hygiene_regression_no_temp(tmp_path: Path) -> None:
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    root = tmp_path / "root"
    r = _seq(root, at=AT(0), targets=["docs/draft"], reason="幂等申请")
    rid = r["id"]
    snap = _tree(root)
    r_again = _seq(root, at=AT(0), targets=["docs/draft"], reason="幂等申请")
    assert r_again["already"] is True and r_again["written"] is False and r_again["id"] == rid and _tree(root) == snap
    r_other = _seq(root, at=AT(0), targets=["docs/draft"], reason="另一份申请")
    assert r_other["id"] != rid and r_other["written"] is True
    assert _ok(_cli(root, "list"))["count"] == 2
    # approve and show digests/fields
    a = pr.approve(root, rid, confirm=True, by="张三", reason="同意", scope="once", at=AT(1))
    gid = a["grant"]["id"]
    s = pr.show(root, rid, at=AT(2))
    _validate("show", s)
    assert s["id"] == rid and s["request_digest"] == _req(root, rid)["request_digest"] == a["request_digest"]
    assert s["grant_digest"] == _grant(root, gid)["grant_digest"] == a["grant_digest"]
    assert s["effective_status"] == "approved" and s["audit_entries_count"] == len(s["audit_entries"]) == 2
    assert s["show_digest"] == digest({k: v for k, v in s.items() if k != "show_digest"})
    assert pr.show(root, rid, at=AT(2)) == s  # deterministic read-only
    # list includes valid summaries and a corrupt request goes to invalid (not silently skipped)
    bad_id = "prq_" + "f" * 16
    (root / "permission-requests" / (bad_id + ".json")).write_bytes(b"{not json")
    li = pr.list_requests(root)
    _validate("list", li)
    assert li["count"] == 2 and sorted(i["id"] for i in li["requests"]) == sorted([rid, r_other["id"]])
    assert len(li["invalid"]) == 1 and li["invalid"][0]["id"] == bad_id and li["invalid"][0]["path"] == "permission-requests/" + bad_id + ".json"
    assert "request_bad_json" in li["invalid"][0]["reason"]
    one = [i for i in li["requests"] if i["id"] == rid][0]
    assert one["status"] == "approved" and one["grant_id"] == gid and one["grant_status"] == "active" and one["uses_count"] == 0
    assert one["effective_status"] == "approved" and one["request_digest"] == _req(root, rid)["request_digest"]
    assert li["list_digest"] == digest({k: v for k, v in li.items() if k != "list_digest"})
    assert pr.verify(root)["state"] == "invalid"  # authoritative verify sees the corrupt file
    # performance: 12 full request→approve→execute cycles, deterministic, no sleeps/retries
    root2 = tmp_path / "perf"
    t0 = time.monotonic()
    for i in range(12):
        p = _seq(root2, at="2026-12-19T06:%02d:00Z" % i, targets=["docs/p%d" % i], reason="性能申请 %d" % i)
        aa = pr.approve(root2, p["id"], confirm=True, by="张三", reason="同意", at="2026-12-19T06:%02d:30Z" % i)
        xx = pr.execute(root2, p["id"], target="docs/p%d" % i, value={"i": i}, at="2026-12-19T06:%02d:40Z" % i)
        assert xx["status"] == "used" and aa["status"] == "approved"
    elapsed = time.monotonic() - t0
    perf_results.append(perf_gate.check_samples("v7_62_e2e.elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(elapsed) * 1000.0], environment=_perf_env))
    assert pr.verify(root2)["state"] == "valid"
    assert pr.verify(root2)["checks"]["requests"] == 12 and pr.verify(root2)["checks"]["audit_entries"] == 36
    # new/modified text files: UTF-8 no BOM, LF only (no post-hoc conversion)
    new_files: list[Path] = [MODULE, CMD_MODULE, TEST_FILE, CLI_DOC, SCHEMA_DIR / "error_codes.json", PLAN_DOC]
    new_files += sorted(SCHEMA_ROOT.glob("*.json"))
    new_files += sorted(p for p in FX.rglob("*") if p.is_file())
    assert len(new_files) >= 25
    for p in new_files:
        raw = p.read_bytes()
        assert not raw.startswith(BOM), p
        assert b"\r\n" not in raw, p
        raw.decode("utf-8")
    # fixture digests recomputed from final LF disk bytes
    assert (ROOT_FX / "permission-requests" / (ONCE_ID + ".json")).read_bytes() == canonical_bytes(_req(ROOT_FX, ONCE_ID))
    assert (ROOT_FX / "permission-grants" / (ONCE_GRANT + ".json")).read_bytes() == canonical_bytes(_grant(ROOT_FX, ONCE_GRANT))
    assert (ROOT_FX / "permission-audit" / "log.json").read_bytes() == canonical_bytes(_audit_raw(ROOT_FX))
    assert _audit_raw(ROOT_FX)["audit_digest"] == EX["audit"]["audit_digest"] == pr.verify(ROOT_FX)["audit_digest"]
    # V7-61 / V7-54 regression smoke (read-only)
    assert hp.verify(REPO / "app" / "fixtures" / "handoff" / "pack")["state"] == "valid"
    assert "NF-HND-007" in CODES and "NF-CST-007" in CODES and "NF-PRM-007" in CODES
    assert _run_argv(["handoff", "--help"]).returncode == 0
    assert "handoff" in _run_argv(["--help"]).stdout and "permission" in _run_argv(["--help"]).stdout
    vfx = _cli(ROOT_FX, "verify", human=True)
    assert vfx.returncode == 0 and "permission verify" in vfx.stdout and "valid" in vfx.stdout, vfx.stdout[:300]
    # no temp/undefined files landed in repo root or fixture dirs
    assert not (REPO / "undefined").exists() and not (REPO / "temp").exists()
    assert not list(FX.rglob("*undefined*")) and not list(FX.rglob("*.tmp")) and not list(FX.rglob("*.bak"))
    assert not list(SCHEMA_ROOT.glob("*.tmp"))
    assert not list((root / "permission-requests").glob(".nf-tmp-*"))
    perf_gate.enforce(perf_results)
