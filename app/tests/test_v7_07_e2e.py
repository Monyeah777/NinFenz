"""V7-07 生产单冻结与解冻（order-freeze）e2e（14 道）。

覆盖 S1–S5：schema/fixtures/错误码；已交付(released)/已审(closed)冻结与基线摘要；draft/unknown 拒绝；
缺 confirm/reason/by 与机器身份零写；guard 拒绝变更给冻结 id/人/原因+替代动作、未变/未冻结/无关单允许；
实际 CLI 变更入口（order edit/revise/close/archive/release/run/recover-runs）被真实拦截；
解冻缺角色/未授权/缺字段零写；owner/release_manager 解冻成功追加 history 不删旧；解冻后可改、可再冻结；
冻结单可派生 V7-04 支线 / V7-02 系列续作且原单不变；tamper/drift fail-closed；CLI 人读/文件/stdin；性能与文档。
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import time
from pathlib import Path

import jsonschema
import pytest

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import order_freeze as of  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-07_FREEZE_UNFREEZE_TOP_BENCHMARK.md"
RSCHEMA = SCHEMA_DIR / "order-freeze" / "nf-order-freeze.schema.json"
FX = REPO / "app" / "fixtures" / "order-freeze"
AT = "2026-12-18T21:00:00+08:00"
AT_REL = "2026-12-18T21:01:00+08:00"
AT_CLOSE = "2026-12-18T21:02:00+08:00"
AT_FRZ = "2026-12-18T21:05:00+08:00"
AT_UNFRZ = "2026-12-18T21:07:00+08:00"
AT_REVISE = "2026-12-18T21:10:00+08:00"
AT_EDIT = "2026-12-18T21:11:00+08:00"
AT_REL2 = "2026-12-18T21:12:00+08:00"
AT_FRZ2 = "2026-12-18T21:15:00+08:00"
AT_LATER = "2026-12-18T21:16:00+08:00"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
FRZ_CODES = [f"NF-FRZ-{i:03d}" for i in range(1, 14)]
BT = chr(96)


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("order-freeze", "--root", str(root)) if human else ("--json", "order-freeze", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin)


def _ord(root: Path, *args: str):
    return run_cli("--json", "order", "--root", str(root), *args)


def _env(res) -> dict:
    return res.envelope()


def _ok_res(res) -> dict:
    env = _env(res)
    assert env["ok"] is True, (env, res.stderr[:800])
    return env["result"]


def _err_res(res, code: str) -> dict:
    env = _env(res)
    assert env["ok"] is False and env["error"]["code"] == code, (env, res.stderr[:800])
    e = env["error"]
    assert e.get("message") and e.get("fix"), e
    if code in CODES:
        assert res.returncode == CODES[code]["exit"], (code, res.returncode, CODES[code]["exit"])
    return env


def _ok(res) -> dict:
    return _ok_res(res)


def _err(res, code: str) -> dict:
    return _err_res(res, code)


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _tree(root: Path) -> dict:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _order_path(root: Path, oid: str) -> Path:
    return root / "orders" / f"{oid}.json"


def _base_patch(title: str = "冻结测试单") -> dict:
    return {
        "title": title,
        "intent": "交付一个可冻结的生产基线",
        "inputs": [{"slot": "brief", "uri": "inputs/a.md", "digest": "a" * 64, "kind": "file"}],
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
        "parameters": {"audience": "kids", "rounds": 1},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}],
        "tags": ["v1"],
    }


def _make_order(root: Path, oid: str, patch: dict | None = None, *, title: str = "冻结测试单", at: str = AT) -> Path:
    p = _base_patch(title)
    for k, v in (patch or {}).items():
        p[k] = copy.deepcopy(v)
    pp = root / f"patch-{oid}.json"
    _write_json(pp, p)
    _ok_res(_ord(root, "new", "--legacy", "--id", oid, "--from", str(pp), "--at", at))
    return _order_path(root, oid)


def _release(root: Path, oid: str, at: str = AT_REL) -> None:
    _ok_res(_ord(root, "release", oid, "--at", at))


def _make_released(root: Path, oid: str, *, state: str = "released", title: str = "冻结测试单", at: str = AT) -> Path:
    path = _make_order(root, oid, title=title, at=at)
    _release(root, oid)
    if state == "closed":
        _ok_res(_ord(root, "close", oid, "--reason", "交付关闭", "--at", AT_CLOSE))
    elif state != "released":
        raise AssertionError(state)
    return path


def _freeze(root: Path, oid: str, *, at: str = AT_FRZ, by: str = "human:alice", name: str | None = "Alice",
            role: str | None = "owner", reason: str = "交付基线冻结", fid: str | None = None, confirm: bool = True) -> dict:
    args = ["freeze", oid, "--reason", reason, "--by", by, "--at", at]
    if name is not None:
        args += ["--name", name]
    if role is not None:
        args += ["--role", role]
    if fid is not None:
        args += ["--id", fid]
    if confirm:
        args += ["--confirm"]
    return _ok(_cli(root, *args))


def _unfreeze(root: Path, fid: str, *, at: str = AT_UNFRZ, by: str = "human:bob", name: str | None = "Bob",
              role: str | None = "release_manager", reason: str = "需要修订交付材料", confirm: bool = True):
    args = ["unfreeze", fid, "--reason", reason, "--by", by, "--at", at]
    if name is not None:
        args += ["--name", name]
    if role is not None:
        args += ["--role", role]
    if confirm:
        args += ["--confirm"]
    return _cli(root, *args)


def _frozen_case(root: Path, oid: str, **kw) -> tuple[Path, str, str]:
    path = _make_released(root, oid, **{k: v for k, v in kw.items() if k == "state"})
    before = path.read_bytes()
    res = _freeze(root, oid)
    assert path.read_bytes() == before
    return path, res["freeze_id"], res["order_digest"]


# 1 schema / fixtures / help / error codes
def test_q01_schemas_fixtures_help_error_codes(tmp_path: Path):
    sc = _read(RSCHEMA)
    assert sc["$id"] == "https://ninfenz.dev/app/schema/order-freeze/nf-order-freeze.schema.json"
    assert sc["additionalProperties"] is False
    for k in ["schema", "id", "order_id", "order_digest", "order_revision", "order_state_at_freeze",
              "artifacts", "artifacts_digest", "status", "frozen_by", "frozen_at", "reason",
              "unfreeze", "history", "previous_freeze_id", "previous_freeze_digest", "freeze_digest"]:
        assert k in sc["required"], k
    assert set(sc["properties"]["order_state_at_freeze"]["enum"]) == {"released", "closed"}
    assert set(sc["properties"]["status"]["enum"]) == {"active", "released"}
    assert set(sc["$defs"]["unfreeze"]["properties"]["role"]["enum"]) == {"owner", "release_manager"}
    assert sc["$defs"]["principal"]["properties"]["kind"] == {"const": "human"}
    assert not (SCHEMA_DIR / "nf-order-freeze.schema.json").exists()
    va = _read(FX / "valid" / "nf-order-freeze-active.json")
    vr = _read(FX / "valid" / "nf-order-freeze-released.json")
    jsonschema.validate(va, sc)
    jsonschema.validate(vr, sc)
    assert of.validate_record(va) == [] and of.validate_record(vr) == []
    assert va["status"] == "active" and va["unfreeze"] is None and len(va["history"]) == 1
    assert vr["status"] == "released" and len(vr["history"]) == 2
    assert vr["history"][0] == va["history"][0]  # 旧 frozen 事件逐字节保留
    assert of.record_digest(vr) == vr["freeze_digest"] and vr["freeze_digest"] != va["freeze_digest"]
    files = sorted((FX / "invalid").glob("*.json"))
    assert len(files) >= 5
    validator = jsonschema.Draft202012Validator(sc)
    for f in files:
        doc = _read(f)
        schema_bad = bool(list(validator.iter_errors(doc)))
        issues = of.validate_record(doc)
        assert schema_bad or issues, f.name
        if not schema_bad and f.name != "inv-bad-digest.json":
            assert issues and issues[0]["code"] == "NF-FRZ-001", (f.name, issues)
        if f.name == "inv-bad-digest.json":
            assert issues and issues[0]["code"] == "NF-FRZ-003", issues
    for code in FRZ_CODES:
        assert code in CODES, code
        assert CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"]
    assert all(CODES[c]["exit"] == 3 for c in ["NF-FRZ-003", "NF-FRZ-006", "NF-FRZ-007", "NF-FRZ-008", "NF-FRZ-009", "NF-FRZ-010", "NF-FRZ-012", "NF-FRZ-013"])
    h = run_cli("order-freeze", "--help")
    assert h.returncode == 0
    for sub in ("freeze", "unfreeze", "show", "list", "check-change", "verify"):
        assert sub in h.stdout, sub
        sh = run_cli("order-freeze", sub, "--help")
        assert sh.returncode == 0 and sub in sh.stdout, sub


# 2 eligible released/closed freeze + baseline/artifacts/by/history + show/list/verify
def test_q02_freeze_released_and_closed_capture_baseline(tmp_path: Path):
    root = tmp_path / "root"
    p_rel = _make_released(root, "po_rel-0001", state="released")
    p_cls = _make_released(root, "po_cls-0001", state="closed")
    doc_rel, doc_cls = _read(p_rel), _read(p_cls)
    bytes_rel, bytes_cls = p_rel.read_bytes(), p_cls.read_bytes()
    r1 = _freeze(root, "po_rel-0001", at=AT_FRZ, fid="of_0000000000000001")
    r2 = _freeze(root, "po_cls-0001", at=AT_FRZ, fid="of_0000000000000002")
    for res, doc, state, oid, fid, path in [(r1, doc_rel, "released", "po_rel-0001", "of_0000000000000001", p_rel),
                                            (r2, doc_cls, "closed", "po_cls-0001", "of_0000000000000002", p_cls)]:
        rec = res["record"]
        assert res["action"] == "frozen" and rec["schema"] == "nf-order-freeze/1"
        assert rec["id"] == fid and rec["order_id"] == oid and rec["status"] == "active"
        assert rec["order_digest"] == digest(doc) and res["order_digest"] == digest(doc)
        assert rec["order_revision"] == doc["revision"] and rec["order_state_at_freeze"] == state
        assert rec["frozen_by"] == {"id": "human:alice", "kind": "human", "name": "Alice", "role": "owner"}
        assert rec["frozen_at"] == AT_FRZ and rec["reason"] == "交付基线冻结"
        assert rec["unfreeze"] is None and len(rec["history"]) == 1
        h0 = rec["history"][0]
        assert h0["event"] == "frozen" and h0["seq"] == 1 and h0["by"] == rec["frozen_by"] and h0["order_digest"] == rec["order_digest"]
        assert rec["previous_freeze_id"] is None and rec["previous_freeze_digest"] is None
        expected_arts = of.snapshot_artifacts(doc)["artifacts"]
        assert rec["artifacts"] == expected_arts and len(rec["artifacts"]) == 1
        assert rec["artifacts"][0]["kind"] == "target"
        assert rec["artifacts_digest"] == digest(rec["artifacts"])
        assert rec["freeze_digest"] == of.record_digest(rec)
        disk = root / "order-freezes" / oid / f"{fid}.json"
        assert disk.is_file() and _read(disk) == rec
        sh = _ok(_cli(root, "show", fid))
        assert sh["verified"] is True and sh["record"] == rec and sh["active"] is True
        assert sh["checks"]["order_digest_matches_baseline"] is True and sh["checks"]["order_valid"] is True
        v = _ok(_cli(root, "verify", fid))
        assert v["verified"] is True and v["status"] == "active" and v["lifecycle_changed_since_freeze"] is False
        vp = _ok(_cli(root, "verify", oid))
        assert vp["verified"] is True and vp["active_freeze_id"] == fid and vp["total"] == 1
    assert p_rel.read_bytes() == bytes_rel and p_cls.read_bytes() == bytes_cls
    sp = _ok(_cli(root, "show", "po_rel-0001"))
    assert sp["total"] == 1 and sp["active_freeze_id"] == "of_0000000000000001" and sp["verified"] is True
    lst = _ok(_cli(root, "list"))
    assert lst["total"] == 2 and lst["valid_count"] == 2 and lst["invalid_count"] == 0
    assert {f["freeze_id"] for f in lst["freezes"]} == {"of_0000000000000001", "of_0000000000000002"}
    assert lst["list_digest"] == _ok(_cli(root, "list"))["list_digest"]
    assert len(lst["freezes"][0]["freeze_digest"]) == 64


# 3 reject draft/archived/unknown/invalid orders zero-write
def test_q03_rejects_draft_archived_unknown_and_invalid(tmp_path: Path):
    root = tmp_path / "root"
    _make_order(root, "po_draft-0001")
    _make_order(root, "po_arch-0001")
    _ok_res(_ord(root, "archive", "po_arch-0001", "--at", AT_REL))
    _make_released(root, "po_arch2-0001", state="closed")
    _ok_res(_ord(root, "archive", "po_arch2-0001", "--at", AT_FRZ))
    before = _tree(root)
    e = _err(_cli(root, "freeze", "po_draft-0001", "--reason", "x", "--by", "human:alice", "--confirm"), "NF-FRZ-005")
    assert e["result"]["state"] == "draft" and e["result"]["freeze_written"] is False
    e2 = _err(_cli(root, "freeze", "po_arch-0001", "--reason", "x", "--by", "human:alice", "--confirm"), "NF-FRZ-005")
    assert e2["result"]["state"] == "archived"
    _err(_cli(root, "freeze", "po_arch2-0001", "--reason", "x", "--by", "human:alice", "--confirm"), "NF-FRZ-005")
    _err(_cli(root, "freeze", "po_missing-0001", "--reason", "x", "--by", "human:alice", "--confirm"), "NF-FRZ-004")
    _err(_cli(root, "freeze", "not-an-id", "--reason", "x", "--by", "human:alice", "--confirm"), "NF-FRZ-004")
    bad = root / "orders" / "po_badjson-0001.json"
    bad.write_text("{not json", encoding="utf-8")
    before = _tree(root)
    _err(_cli(root, "freeze", "po_badjson-0001", "--reason", "x", "--by", "human:alice", "--confirm"), "NF-FRZ-004")
    assert _tree(root) == before
    assert not (root / "order-freezes").exists()
    _err(_cli(root, "check-change", "po_draft-0001", "--fields", '{"title":"x"}'), "NF-FRZ-004") if False else None


# 4 confirm/reason/by gates and non-human rejection zero-write
def test_q04_freeze_missing_confirm_reason_by_nonhuman_zero_write(tmp_path: Path):
    root = tmp_path / "root"
    p = _make_released(root, "po_gate-0001")
    before = _tree(root)
    ob = p.read_bytes()
    cases = [
        ["freeze", "po_gate-0001", "--reason", "x", "--by", "human:alice"],  # no confirm
        ["freeze", "po_gate-0001", "--by", "human:alice", "--confirm"],  # no reason
        ["freeze", "po_gate-0001", "--reason", "   ", "--by", "human:alice", "--confirm"],
        ["freeze", "po_gate-0001", "--reason", "x", "--confirm"],  # no by
        ["freeze", "po_gate-0001", "--reason", "x", "--by", "   ", "--confirm"],
        ["freeze", "po_gate-0001", "--reason", "x", "--by", "ai:bot", "--confirm"],
        ["freeze", "po_gate-0001", "--reason", "x", "--by", "agent:writer", "--role", "owner", "--confirm"],
        ["freeze", "po_gate-0001", "--reason", "x", "--by", "human:alice", "--at", "", "--confirm"],
    ]
    for args in cases:
        e = _err(_cli(root, *args), "NF-FRZ-006")
        assert e["result"]["freeze_written"] is False and e["result"]["order_written"] is False
    assert _tree(root) == before and p.read_bytes() == ob and not (root / "order-freezes").exists()
    # 省略 --name：取 id 冒号后的名字，仍为具名 human principal
    ok = _ok(_cli(root, "freeze", "po_gate-0001", "--reason", "真正冻结", "--by", "human:carol", "--confirm"))
    assert ok["record"]["frozen_by"] == {"id": "human:carol", "kind": "human", "name": "carol"}
    assert ok["record"]["frozen_at"] and ok["record"]["status"] == "active"
    assert p.read_bytes() == ob


# 5 check-change guard: deny + alternatives; unchanged/unrelated/nonfrozen allowed
def test_q05_guard_denies_change_with_alternatives_and_allows_unchanged(tmp_path: Path):
    root = tmp_path / "root"
    _make_released(root, "po_guard-0001")
    _make_released(root, "po_other-0001")
    res = _freeze(root, "po_guard-0001")
    fid, base = res["freeze_id"], res["order_digest"]
    other = "0" * 64 if base != "0" * 64 else "1" * 64
    before = _tree(root)
    env = _err(_cli(root, "check-change", "po_guard-0001", "--proposed-digest", other), "NF-FRZ-008")
    r = env["result"]
    assert r["allowed"] is False and r["denied"] is True and r["code"] == "NF-FRZ-008"
    assert r["freeze_id"] == fid and r["order_id"] == "po_guard-0001"
    assert r["frozen_by"]["id"] == "human:alice" and r["frozen_by"]["name"] == "Alice" and r["reason"] == "交付基线冻结"
    assert r["baseline_digest"] == base and r["current_digest"] == base and r["proposed_digest"] == other
    assert r["order_written"] is False
    msg = env["error"]["message"]
    assert fid in msg and "Alice" in msg and "human:alice" in msg and "交付基线冻结" in msg
    acts = {a["action"]: a for a in r["alternatives"]}
    assert set(acts) == {"order-branch create", "production-series next"}
    assert "nf order-branch create --from po_guard-0001" in acts["order-branch create"]["command"]
    assert "nf production-series next --from po_guard-0001" in acts["production-series next"]["command"]
    assert acts["order-branch create"]["engine"] == "V7-04" and acts["production-series next"]["engine"] == "V7-02"
    assert fid in r["unfreeze"]["command"] and set(r["unfreeze"]["allowed_roles"]) == {"owner", "release_manager"}
    assert _tree(root) == before
    # 未变：相同 digest / 相同字段值允许（no-op）
    same = _ok(_cli(root, "check-change", "po_guard-0001", "--proposed-digest", base))
    assert same["allowed"] is True and same["frozen"] is True and same["would_change"] is False and same["decision"] == "unchanged"
    same2 = _ok(_cli(root, "check-change", "po_guard-0001", "--fields", '{"title":"冻结测试单","intent":"交付一个可冻结的生产基线"}'))
    assert same2["allowed"] is True and same2["would_change"] is False and same2["freeze_id"] == fid
    # --fields 改变：拒绝并给替代动作；Nested 字段同理
    e2 = _err(_cli(root, "check-change", "po_guard-0001", "--fields", '{"title":"偷偷改标题"}'), "NF-FRZ-008")
    assert e2["result"]["freeze_id"] == fid and len(e2["result"]["alternatives"]) == 2
    _err(_cli(root, "check-change", "po_guard-0001", "--fields", '{"parameters":{"rounds":2}}'), "NF-FRZ-008")
    # 无关/未冻结订单允许变更（draft 也可评估；只读）
    oth = _ok(_cli(root, "check-change", "po_other-0001", "--fields", '{"title":"未冻结可改"}'))
    assert oth["allowed"] is True and oth["frozen"] is False and oth["would_change"] is True and oth["alternatives"] == []
    o2 = _ok(_cli(root, "check-change", "po_other-0001", "--proposed-digest", other))
    assert o2["allowed"] is True and o2["would_change"] is True and o2["freeze_id"] is None
    _make_order(root, "po_draft-0002")
    od = _ok(_cli(root, "check-change", "po_draft-0002", "--fields", '{"title":"草稿可改"}'))
    assert od["allowed"] is True and od["frozen"] is False
    # 参数错误 → 011，零写
    _err(_cli(root, "check-change", "po_guard-0001"), "NF-FRZ-011")
    _err(_cli(root, "check-change", "po_guard-0001", "--proposed-digest", base, "--fields", '{"title":"x"}'), "NF-FRZ-011")
    _err(_cli(root, "check-change", "po_guard-0001", "--proposed-digest", "XYZ"), "NF-FRZ-011")
    _err(_cli(root, "check-change", "po_guard-0001", "--fields", "[1,2]"), "NF-FRZ-011")
    _err(_cli(root, "check-change", "po_guard-0001", "--fields", "{bad json"), "NF-FRZ-011")
    assert _tree(root) == before or set(_tree(root)) - set(before) == {"patch-po_draft-0002.json", "orders/po_draft-0002.json"}


# 6 actual order CLI mutation entries are really intercepted + zero-write
def test_q06_order_cli_mutations_intercepted(tmp_path: Path):
    root = tmp_path / "root"
    p = _make_released(root, "po_mut-0001")
    res = _freeze(root, "po_mut-0001")
    fid = res["freeze_id"]
    ob = p.read_bytes()
    patch = _write_json(tmp_path / "edit.json", {"title": "被拒的修改"})
    cases = [
        _ord(root, "edit", "po_mut-0001", "--from", str(patch), "--at", AT_EDIT),
        _ord(root, "revise", "po_mut-0001", "--at", AT_REVISE),
        _ord(root, "close", "po_mut-0001", "--reason", "done", "--at", AT_EDIT),
        _ord(root, "release", "po_mut-0001", "--at", AT_EDIT),
        _ord(root, "archive", "po_mut-0001", "--at", AT_EDIT),
        _ord(root, "run", "po_mut-0001", "--plan", str(tmp_path / "no-such-plan.json"), "--at", AT_EDIT),
        _ord(root, "recover-runs", "po_mut-0001", "--at", AT_EDIT),
    ]
    for r in cases:
        env = _err_res(r, "NF-FRZ-008")
        rr = env["result"]
        assert rr["freeze_id"] == fid and rr["allowed"] is False and rr["order_written"] is False
        assert {a["action"] for a in rr["alternatives"]} == {"order-branch create", "production-series next"}
        assert fid in env["error"]["message"] and "Alice" in env["error"]["message"] and "交付基线冻结" in env["error"]["message"]
    assert p.read_bytes() == ob and _read(p)["state"] == "released"
    assert _read(p)["revision"] == 1 and _read(p)["title"] == "冻结测试单"
    assert not (root / "orders" / "revisions").exists()
    assert not (root / "runs").exists()
    # 被冻结单仍可只读 show/check
    assert _ok_res(_ord(root, "show", "po_mut-0001"))["order"]["state"] == "released"
    # 未冻结另一单的 edit 仍正常（hook 不影响正常生命周期）
    p_other = _make_released(root, "po_free-0001")
    _ok_res(_ord(root, "revise", "po_free-0001", "--at", AT_REVISE))
    _ok_res(_ord(root, "edit", "po_free-0001", "--from", str(patch), "--at", AT_EDIT))
    assert _read(p_other)["state"] == "draft" and _read(p_other)["title"] == "被拒的修改"


# 7 unfreeze unauthorized / missing fields -> zero-write
def test_q07_unfreeze_unauthorized_or_missing_fields_zero_write(tmp_path: Path):
    root = tmp_path / "root"
    _make_released(root, "po_perm-0001")
    res = _freeze(root, "po_perm-0001")
    fid = res["freeze_id"]
    fpath = root / "order-freezes" / "po_perm-0001" / f"{fid}.json"
    before_tree = _tree(root)
    before_bytes = fpath.read_bytes()
    deny_cases = [
        ["unfreeze", fid, "--reason", "x", "--by", "human:bob", "--confirm"],  # 无 role
        ["unfreeze", fid, "--reason", "x", "--by", "human:bob", "--role", "editor", "--confirm"],
        ["unfreeze", fid, "--reason", "x", "--by", "human:bob", "--role", "admin", "--confirm"],
        ["unfreeze", fid, "--reason", "x", "--by", "ai:bot", "--role", "owner", "--confirm"],
        ["unfreeze", fid, "--reason", "x", "--by", "agent:ai", "--role", "release_manager", "--confirm"],
    ]
    for args in deny_cases:
        e = _err(_cli(root, *args), "NF-FRZ-009")
        assert e["result"]["freeze_written"] is False and e["result"]["status"] == "unchanged"
        assert "owner" in e["result"]["allowed_roles"] and "release_manager" in e["result"]["allowed_roles"]
    gate_cases = [
        ["unfreeze", fid, "--reason", "x", "--by", "human:bob", "--role", "owner"],  # no confirm
        ["unfreeze", fid, "--by", "human:bob", "--role", "owner", "--confirm"],  # no reason
        ["unfreeze", fid, "--reason", "  ", "--by", "human:bob", "--role", "owner", "--confirm"],
        ["unfreeze", fid, "--reason", "x", "--role", "owner", "--confirm"],  # no by
        ["unfreeze", fid, "--reason", "x", "--by", "human:bob", "--role", "owner", "--at", "", "--confirm"],
    ]
    for args in gate_cases:
        _err(_cli(root, *args), "NF-FRZ-006")
    assert _tree(root) == before_tree and fpath.read_bytes() == before_bytes
    assert _read(fpath)["status"] == "active" and len(_read(fpath)["history"]) == 1
    e = _err(_cli(root, "check-change", "po_perm-0001", "--fields", '{"title":"still frozen"}'), "NF-FRZ-008")
    assert e["result"]["freeze_id"] == fid


# 8 authorized unfreeze (owner + release_manager) appends history and keeps old event
def test_q08_unfreeze_authorized_appends_history(tmp_path: Path):
    root = tmp_path / "root"
    _make_released(root, "po_unfrz-0001")
    _make_released(root, "po_unfrz-0002")
    r1 = _freeze(root, "po_unfrz-0001")
    r2 = _freeze(root, "po_unfrz-0002")
    fid1, fid2 = r1["freeze_id"], r2["freeze_id"]
    old1 = copy.deepcopy(r1["record"])
    old2 = copy.deepcopy(r2["record"])
    u1 = _ok(_unfreeze(root, fid1, by="human:carol", name="Carol", role="owner", at=AT_UNFRZ, reason="owner 解冻"))
    assert u1["action"] == "unfrozen" and u1["status"] == "released"
    rec = u1["record"]
    assert rec["id"] == fid1 and rec["status"] == "released"
    assert rec["unfreeze"]["by"] == {"id": "human:carol", "kind": "human", "name": "Carol", "role": "owner"}
    assert rec["unfreeze"]["role"] == "owner" and rec["unfreeze"]["permission"] == "order-freeze.unfreeze"
    assert rec["unfreeze"]["at"] == AT_UNFRZ and rec["unfreeze"]["reason"] == "owner 解冻"
    assert len(rec["history"]) == 2 and rec["history"][0] == old1["history"][0]
    h1 = rec["history"][1]
    assert h1["seq"] == 2 and h1["event"] == "unfrozen" and h1["role"] == "owner" and h1["order_digest"] == old1["order_digest"]
    assert h1["by"] == rec["unfreeze"]["by"] and h1["permission"] == "order-freeze.unfreeze"
    assert rec["order_digest"] == old1["order_digest"] and rec["frozen_by"] == old1["frozen_by"] and rec["frozen_at"] == old1["frozen_at"]
    assert rec["freeze_digest"] == of.record_digest(rec) and rec["freeze_digest"] != old1["freeze_digest"]
    assert u1["previous_freeze_digest"] == old1["freeze_digest"]
    disk = root / "order-freezes" / "po_unfrz-0001" / f"{fid1}.json"
    assert _read(disk) == rec
    # release_manager 同样允许
    u2 = _ok(_unfreeze(root, fid2, by="human:dave", name="Dave", role="release_manager", at=AT_UNFRZ))
    assert u2["record"]["status"] == "released" and u2["record"]["unfreeze"]["role"] == "release_manager"
    assert u2["record"]["unfreeze"]["by"]["name"] == "Dave" and len(u2["record"]["history"]) == 2
    # 旧 freeze 可查、verify 仍通过并报告生命周期已变化（若订单改动）
    sh = _ok(_cli(root, "show", fid1))
    assert sh["record"] == rec and sh["active"] is False and sh["verified"] is True
    assert sh["record"]["history"][0] == old1["history"][0]
    v = _ok(_cli(root, "verify", fid1))
    assert v["verified"] is True and v["status"] == "released" and v["checks"]["active_baseline_ok"] is True
    vp = _ok(_cli(root, "verify", "po_unfrz-0001"))
    assert vp["verified"] is True and vp["active_freeze_id"] is None and vp["total"] == 1
    # 重复解冻旧记录 → 010 零写
    before = disk.read_bytes()
    _err(_unfreeze(root, fid1), "NF-FRZ-010")
    assert disk.read_bytes() == before


# 9 after unfreeze change allowed; old record history remains
def test_q09_after_unfreeze_change_allowed(tmp_path: Path):
    root = tmp_path / "root"
    p = _make_released(root, "po_after-0001")
    res = _freeze(root, "po_after-0001")
    fid, base = res["freeze_id"], res["order_digest"]
    _ok(_unfreeze(root, fid))
    env = _cli(root, "check-change", "po_after-0001", "--fields", '{"title":"解冻后新标题"}')
    chk = _ok(env)
    assert chk["allowed"] is True and chk["frozen"] is False and chk["would_change"] is True and chk["freeze_id"] is None
    rev = _ok_res(_ord(root, "revise", "po_after-0001", "--at", AT_REVISE))
    assert rev["order"]["state"] == "draft" and rev["order"]["revision"] == 2
    patch = _write_json(tmp_path / "edit-after.json", {"title": "解冻后新标题"})
    ed = _ok_res(_ord(root, "edit", "po_after-0001", "--from", str(patch), "--at", AT_EDIT))
    assert ed["order"]["title"] == "解冻后新标题" and ed["order"]["state"] == "draft"
    assert _read(p)["title"] == "解冻后新标题" and digest(_read(p)) != base
    # 旧记录仍在且可 verify；订单合法改动标 lifecycle_changed_since_freeze
    v = _ok(_cli(root, "verify", fid))
    assert v["verified"] is True and v["status"] == "released" and v["lifecycle_changed_since_freeze"] is True
    assert v["checks"]["order_digest_matches_baseline"] is False
    sh = _ok(_cli(root, "show", fid))
    assert sh["active"] is False and sh["verified"] is True and sh["record"]["history"][0]["event"] == "frozen"
    assert len(sh["record"]["history"]) == 2


# 10 re-freeze chains previous digest; only one active; old record untouched
def test_q10_refreeze_chains_and_blocks_again(tmp_path: Path):
    root = tmp_path / "root"
    p = _make_released(root, "po_refrz-0001")
    r1 = _freeze(root, "po_refrz-0001")
    fid1, base1 = r1["freeze_id"], r1["order_digest"]
    fpath1 = root / "order-freezes" / "po_refrz-0001" / f"{fid1}.json"
    u1 = _ok(_unfreeze(root, fid1))
    rel_digest = u1["record"]["freeze_digest"]
    assert rel_digest != r1["freeze_digest"]
    rel_bytes = fpath1.read_bytes()
    assert _read(fpath1)["freeze_digest"] == rel_digest
    _ok_res(_ord(root, "revise", "po_refrz-0001", "--at", AT_REVISE))
    patch = _write_json(tmp_path / "refreeze-edit.json", {"title": "修订版交付基线", "parameters": {"audience": "kids", "rounds": 2}})
    _ok_res(_ord(root, "edit", "po_refrz-0001", "--from", str(patch), "--at", AT_EDIT))
    _ok_res(_ord(root, "release", "po_refrz-0001", "--at", AT_REL2))
    doc2 = _read(p)
    r2 = _freeze(root, "po_refrz-0001", at=AT_FRZ2, reason="修订版再次冻结")
    fid2, base2 = r2["freeze_id"], r2["order_digest"]
    assert fid2 != fid1 and base2 == digest(doc2) and base2 != base1
    rec2 = r2["record"]
    assert rec2["previous_freeze_id"] == fid1 and rec2["previous_freeze_digest"] == rel_digest
    assert rec2["order_revision"] == 2 and rec2["status"] == "active"
    assert rec2["history"][0]["event"] == "frozen" and len(rec2["history"]) == 1
    assert fpath1.read_bytes() == rel_bytes and _read(fpath1)["status"] == "released"
    # 同一单已有 active，再次冻结拒绝且零写
    before = _tree(root)
    _err(_cli(root, "freeze", "po_refrz-0001", "--reason", "重复", "--by", "human:alice", "--confirm"), "NF-FRZ-007")
    _err(_cli(root, "unfreeze", fid1, "--reason", "x", "--by", "human:bob", "--role", "owner", "--confirm"), "NF-FRZ-010")
    assert _tree(root) == before
    # 新 active 再次拦截变更，且给新 freeze id
    e = _err(_cli(root, "check-change", "po_refrz-0001", "--fields", '{"title":"二次变更"}'), "NF-FRZ-008")
    assert e["result"]["freeze_id"] == fid2 and e["result"]["reason"] == "修订版再次冻结" and e["result"]["baseline_digest"] == base2
    e2 = _err_res(_ord(root, "revise", "po_refrz-0001", "--at", AT_LATER), "NF-FRZ-008")
    assert e2["result"]["freeze_id"] == fid2
    # 链与旧记录可查；verify po_ 指到新 active
    lst = _ok(_cli(root, "list", "--order", "po_refrz-0001"))
    assert lst["total"] == 2 and [x["status"] for x in lst["freezes"]] == ["released", "active"]
    sh1 = _ok(_cli(root, "show", fid1))
    assert sh1["record"]["status"] == "released" and sh1["next_freeze_id"] == fid2
    assert sh1["record"]["history"][0] == r1["record"]["history"][0]
    sh2 = _ok(_cli(root, "show", fid2))
    assert sh2["previous_freeze_id"] == fid1 and sh2["chain_length"] == 2 and sh2["verified"] is True
    vp = _ok(_cli(root, "verify", "po_refrz-0001"))
    assert vp["verified"] is True and vp["total"] == 2 and vp["active_freeze_id"] == fid2 and vp["active_freeze_digest"] == r2["freeze_digest"]
    assert [x["freeze_id"] for x in vp["freezes"]] == [fid1, fid2]


# 11 derive new draft from frozen via V7-04 branch and V7-02 series-next; frozen source unchanged
def test_q11_derive_new_versions_from_frozen_source(tmp_path: Path):
    root = tmp_path / "root"
    pb = _make_released(root, "po_frz-branch")
    ps = _make_released(root, "po_frz-series")
    rb = _freeze(root, "po_frz-branch")
    rs = _freeze(root, "po_frz-series")
    pb_bytes, ps_bytes = pb.read_bytes(), ps.read_bytes()
    fb_path = root / "order-freezes" / "po_frz-branch" / f"{rb['freeze_id']}.json"
    fs_path = root / "order-freezes" / "po_frz-series" / f"{rs['freeze_id']}.json"
    fb_bytes, fs_bytes = fb_path.read_bytes(), fs_path.read_bytes()
    # V7-04 order-branch create from frozen mainline
    br = _ok_res(run_cli("--json", "order-branch", "--root", str(root), "create", "--from", "po_frz-branch",
                         "--overrides", '{"title":"冻结单支线新版"}', "--order-id", "po_branch-0001",
                         "--id", "obr_0000000000000001", "--by", "human:alice", "--at", AT_LATER, "--confirm"))
    assert br["parent"]["order_id"] == "po_frz-branch" and br["order"]["state"] == "draft"
    assert br["order_id"] == "po_branch-0001" and br["order"]["title"] == "冻结单支线新版"
    assert br["branch"]["base_digest"] == rb["order_digest"]
    assert pb.read_bytes() == pb_bytes and fb_path.read_bytes() == fb_bytes
    branch_order = root / "orders" / "po_branch-0001.json"
    assert branch_order.is_file() and _read(branch_order)["state"] == "draft"
    # 新 draft 可继续编辑/release（原冻结单不变）
    bpatch = _write_json(tmp_path / "branch-edit.json", {"title": "支线再改"})
    _ok_res(_ord(root, "edit", "po_branch-0001", "--from", str(bpatch), "--at", AT_LATER))
    _ok_res(_ord(root, "release", "po_branch-0001", "--at", AT_LATER))
    assert _read(branch_order)["state"] == "released" and pb.read_bytes() == pb_bytes
    # V7-02 series create + next from frozen
    sc = _ok_res(run_cli("--json", "production-series", "--root", str(root), "create", "--from-order", "po_frz-series",
                         "--name", "冻结单系列", "--id", "ps_0000000000000001", "--by", "human:alice", "--at", AT_LATER, "--confirm"))
    assert sc["root_order_id"] == "po_frz-series" and sc["root_order_digest"] == rs["order_digest"]
    sn = _ok_res(run_cli("--json", "production-series", "--root", str(root), "next", "--from", "po_frz-series",
                         "--overrides", '{"title":"冻结单续作新版"}', "--order-id", "po_next-0001",
                         "--by", "human:alice", "--at", AT_LATER, "--confirm"))
    assert sn["order"]["state"] == "draft" and sn["order_id"] == "po_next-0001" and sn["order"]["title"] == "冻结单续作新版"
    assert sn["node"]["inherits_from"]["order_digest"] == rs["order_digest"]
    assert sn["parent"]["canonical_digest"] == rs["order_digest"]
    assert ps.read_bytes() == ps_bytes and fs_path.read_bytes() == fs_bytes
    next_order = root / "orders" / "po_next-0001.json"
    npatch = _write_json(tmp_path / "next-edit.json", {"title": "续作再改"})
    _ok_res(_ord(root, "edit", "po_next-0001", "--from", str(npatch), "--at", AT_LATER))
    assert _read(next_order)["state"] == "draft" and _read(next_order)["title"] == "续作再改"
    # 两个冻结原单仍 active 且 guard 仍拒绝原地修改; 旧记录仍在
    for oid, rec, path, before in [("po_frz-branch", rb, fb_path, fb_bytes), ("po_frz-series", rs, fs_path, fs_bytes)]:
        e = _err(_cli(root, "check-change", oid, "--fields", '{"title":"原地改冻结单"}'), "NF-FRZ-008")
        assert e["result"]["freeze_id"] == rec["freeze_id"]
        sh = _ok(_cli(root, "show", oid))
        assert sh["active_freeze_id"] == rec["freeze_id"] and sh["verified"] is True and sh["total"] == 1
        assert path.read_bytes() == before
    assert pb.read_bytes() == pb_bytes and ps.read_bytes() == ps_bytes


# 12 tamper of freeze record AND drift of active order fail-closed; restore recovers
def test_q12_tamper_and_active_drift_fail_closed(tmp_path: Path):
    root = tmp_path / "root"
    p = _make_released(root, "po_tamper-0001")
    res = _freeze(root, "po_tamper-0001")
    fid, base = res["freeze_id"], res["order_digest"]
    fpath = root / "order-freezes" / "po_tamper-0001" / f"{fid}.json"
    orig_freeze = fpath.read_bytes()
    orig_order = p.read_bytes()
    # 改冻结记录 → 003；show/verify/list/check-change/order revise 全部 fail-closed 且零写
    tampered = _read(fpath)
    tampered["reason"] = "被篡改的原因"
    _write_json(fpath, tampered)
    _err(_cli(root, "show", fid), "NF-FRZ-003")
    _err(_cli(root, "verify", fid), "NF-FRZ-003")
    _err(_cli(root, "verify", "po_tamper-0001"), "NF-FRZ-003")
    lst = _ok(_cli(root, "list"))
    assert lst["valid_count"] == 0 and lst["invalid_count"] == 1
    assert lst["invalid"][0]["error"]["code"] == "NF-FRZ-003" and fid not in [x["freeze_id"] for x in lst["freezes"]]
    _err(_cli(root, "check-change", "po_tamper-0001", "--proposed-digest", "0" * 64), "NF-FRZ-003")
    ob = p.read_bytes()
    _err_res(_ord(root, "revise", "po_tamper-0001", "--at", AT_REVISE), "NF-FRZ-003")
    assert p.read_bytes() == ob and not (root / "orders" / "revisions").exists()
    # 恢复冻结记录字节 → 正常工作
    fpath.write_bytes(orig_freeze)
    assert _ok(_cli(root, "verify", fid))["verified"] is True
    _err(_cli(root, "check-change", "po_tamper-0001", "--fields", '{"title":"改"}'), "NF-FRZ-008")
    # 订单 active 冻结期间被外部改（合法订单 shape 但 digest 漂移）→ 012
    doc = _read(p)
    doc["title"] = "被外部偷改的标题"
    _write_json(p, doc)
    assert digest(_read(p)) != base
    _err(_cli(root, "check-change", "po_tamper-0001", "--proposed-digest", "0" * 64), "NF-FRZ-012")
    _err(_cli(root, "verify", fid), "NF-FRZ-012")
    _err(_cli(root, "verify", "po_tamper-0001"), "NF-FRZ-012")
    sh = _ok(_cli(root, "show", fid))
    assert sh["verified"] is False and sh["checks"]["active_baseline_ok"] is False and sh["checks"]["order_digest_matches_baseline"] is False
    shp = _ok(_cli(root, "show", "po_tamper-0001"))
    assert shp["verified"] is False and shp["active_drift"]["freeze_id"] == fid and shp["active_drift"]["baseline_digest"] == base
    _err(_unfreeze(root, fid), "NF-FRZ-012")
    assert fpath.read_bytes() == orig_freeze
    _err_res(_ord(root, "revise", "po_tamper-0001", "--at", AT_REVISE), "NF-FRZ-012")
    _err_res(_ord(root, "run", "po_tamper-0001", "--plan", str(tmp_path / "none.json"), "--at", AT_REVISE), "NF-FRZ-012")
    assert not (root / "orders" / "revisions").exists() and not (root / "runs").exists()
    # 恢复订单字节 → verify 通过，guard 恢复为 008
    p.write_bytes(orig_order)
    assert _ok(_cli(root, "verify", fid))["verified"] is True
    _err(_cli(root, "check-change", "po_tamper-0001", "--proposed-digest", "0" * 64), "NF-FRZ-008")


# 13 CLI human / @file / stdin / path / list filters / missing refs / human output
def test_q13_cli_human_files_stdin_filters_and_errors(tmp_path: Path):
    root = tmp_path / "root"
    _make_released(root, "po_cli-0001")
    res = _freeze(root, "po_cli-0001")
    fid, base = res["freeze_id"], res["order_digest"]
    other = "0" * 64 if base != "0" * 64 else "1" * 64
    fields_doc = _write_json(tmp_path / "fields.json", {"title": "来自文件"})
    # @file / 裸路径 / stdin / 内联 都可用，改变即 008
    for args, kw in [(["check-change", "po_cli-0001", "--fields", "@" + str(fields_doc)], {}),
                     (["check-change", "po_cli-0001", "--fields", str(fields_doc)], {}),
                     (["check-change", "po_cli-0001", "--fields", "-"], {"stdin": json.dumps({"title": "stdin 改"}, ensure_ascii=False).encode("utf-8")}),
                     (["check-change", "po_cli-0001", "--fields", '{"title":"内联改"}'], {})]:
        e = _err(_cli(root, *args, **kw), "NF-FRZ-008")
        assert e["result"]["freeze_id"] == fid
        assert len(e["result"]["alternatives"]) == 2
    _err(_cli(root, "check-change", "po_cli-0001", "--fields", "@" + str(tmp_path / "missing.json")), "NF-FRZ-011")
    _err(_cli(root, "check-change", "po_cli-0001", "--proposed-digest", "A" * 64), "NF-FRZ-011")
    # list 过滤与空列表
    assert _ok(_cli(root, "list", "--status", "active"))["total"] == 1
    assert _ok(_cli(root, "list", "--status", "released"))["total"] == 0
    assert _ok(_cli(root, "list", "--order", "po_cli-0001"))["total"] == 1
    assert _ok(_cli(root, "list", "--order", "po_none-0001"))["total"] == 0
    empty = tmp_path / "empty-root"
    emp = _ok(_cli(empty, "list"))
    assert emp["total"] == 0 and emp["invalid_count"] == 0 and emp["freezes"] == [] and len(emp["list_digest"]) == 64
    assert not empty.exists()  # list 只读且空根不建目录
    # 引用/参数错误
    _err(_cli(root, "show", "of_ffffffffffffffff"), "NF-FRZ-002")
    _err(_cli(root, "verify", "of_ffffffffffffffff"), "NF-FRZ-002")
    _err(_cli(root, "verify", "po_none-0001"), "NF-FRZ-002")
    _err(_cli(root, "show", "badref"), "NF-FRZ-011")
    _err(_cli(root, "verify", "badref"), "NF-FRZ-011")
    _err(_cli(root, "list", "--order", "badref"), "NF-FRZ-011")
    _err(_cli(root, "freeze", "po_cli-0001", "--reason", "x", "--by", "human:a", "--id", "badid", "--confirm"), "NF-FRZ-011")
    _err(_cli(root, "unfreeze", "badid", "--reason", "x", "--by", "human:b", "--role", "owner", "--confirm"), "NF-FRZ-011")
    # human 输出（show/list/check-change 拒绝/冻结/解冻）
    sh = _cli(root, "show", fid, human=True)
    assert sh.returncode == 0 and "verified=True" in sh.stdout and fid in sh.stdout and "unfreeze" not in sh.stdout.lower().split("path:")[0]
    ls = _cli(root, "list", human=True)
    assert ls.returncode == 0 and fid in ls.stdout and "total=1" in ls.stdout
    cc = _cli(root, "check-change", "po_cli-0001", "--proposed-digest", other, human=True)
    assert cc.returncode == 3 and "NF-FRZ-008" in cc.stderr and "order-branch create" in cc.stdout and "production-series next" in cc.stdout
    # 解冻后 released 过滤与旧记录 show 的 unfreeze 段
    _ok(_unfreeze(root, fid))
    assert _ok(_cli(root, "list", "--status", "released"))["total"] == 1
    assert _ok(_cli(root, "list", "--status", "active"))["total"] == 0
    sh2 = _cli(root, "show", fid, human=True)
    assert sh2.returncode == 0 and "status=released" in sh2.stdout and "unfreeze:" in sh2.stdout and "Bob" in sh2.stdout
    fr = _cli(root, "freeze", "po_cli-0001", "--reason", "再次", "--by", "human:erin", "--name", "Erin", "--confirm", human=True) if False else None


# 14 perf + docs CLI §69 / plan §10 + existing CLI regression
def test_q14_perf_docs_plan_and_regression(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    cli_text = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    head = "## 69. " + BT + "nf order-freeze" + BT
    assert head in cli_text
    sec = cli_text.split(head, 1)[1]
    for needle in ("nf-order-freeze/1", "order-freeze freeze", "order-freeze unfreeze", "order-freeze show",
                   "order-freeze list", "order-freeze check-change", "order-freeze verify", "NF-FRZ-001", "NF-FRZ-008",
                   "NF-FRZ-009", "NF-FRZ-012", "order-branch create", "production-series next", "order-freezes",
                   "owner", "release_manager", "未做/偏差"):
        assert needle in sec, needle
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "## 10. 收口" in plan_text
    sec10 = plan_text.split("## 10. 收口", 1)[1]
    for needle in ("V7-07", "S1", "S5", "order_freeze.py", "test_v7_07_e2e.py", "14 passed", "未做"):
        assert needle in sec10, needle
    for cmd in ("order", "production-template", "production-series", "order-batch", "order-branch", "watch", "order-merge", "order-freeze"):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and cmd in h.stdout, cmd
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    assert all("code" in c and "exit" in c for c in reg["codes"])
    assert not (SCHEMA_DIR / "nf-order-freeze.schema.json").exists()
    root = tmp_path / "root"
    # 性能：4 单 freeze + 每单 show/verify + 多次 check-change/list
    oids = [f"po_perf-{i}" for i in range(4)]
    for oid in oids:
        _make_released(root, oid, title=f"性能单 {oid}")
    t0 = time.perf_counter()
    recs = [_freeze(root, oid) for oid in oids]
    freeze_elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_07_e2e.freeze_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(freeze_elapsed) * 1000.0], environment=_perf_env))
    fid0, base0 = recs[0]["freeze_id"], recs[0]["order_digest"]
    other = "0" * 64 if base0 != "0" * 64 else "1" * 64
    t1 = time.perf_counter()
    for i in range(8):
        a = _ok(_cli(root, "check-change", oids[0], "--proposed-digest", base0))
        assert a["allowed"] is True and a["freeze_id"] == fid0
        _err(_cli(root, "check-change", oids[i % 4], "--proposed-digest", other), "NF-FRZ-008")
    check_elapsed = time.perf_counter() - t1
    perf_results.append(perf_gate.check_samples("v7_07_e2e.check_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(check_elapsed) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    for _ in range(3):
        assert _ok(_cli(root, "show", fid0))["verified"] is True
        assert _ok(_cli(root, "verify", fid0))["verified"] is True
        lst = _ok(_cli(root, "list"))
        assert lst["total"] == 4 and lst["valid_count"] == 4 and lst["invalid_count"] == 0
    query_elapsed = time.perf_counter() - t2
    perf_results.append(perf_gate.check_samples("v7_07_e2e.query_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(query_elapsed) * 1000.0], environment=_perf_env))
    # 无冻结订单仍可走既有 revise/edit/release 生命周期（hooks 不破坏正常流程）
    p_plain = _make_released(root, "po_plain-0001")
    _ok_res(_ord(root, "revise", "po_plain-0001", "--at", AT_REVISE))
    patch = _write_json(tmp_path / "plain-edit.json", {"title": "普通单可改"})
    _ok_res(_ord(root, "edit", "po_plain-0001", "--from", str(patch), "--at", AT_EDIT))
    _ok_res(_ord(root, "release", "po_plain-0001", "--at", AT_REL2))
    assert _read(p_plain)["state"] == "released" and _read(p_plain)["title"] == "普通单可改"
    assert _read(_order_path(root, oids[0]))["title"] == "性能单 po_perf-0"
    print(f"V7-07 perf: freeze_x4={freeze_elapsed:.2f}s check_x16={check_elapsed:.2f}s query_x3={query_elapsed:.2f}s")
    perf_gate.enforce(perf_results)
