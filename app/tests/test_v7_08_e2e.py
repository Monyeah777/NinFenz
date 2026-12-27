"""V7-08 交付回执与再交付（delivery-receipt）e2e（14 道）。

覆盖 S1–S5：schema/fixtures/错误码；真实 released/closed 订单交付回执绑定 order revision/digest +
真实交付文件 sha256/bytes + when/who（dir 与 manifest 两种入口，缺文件/digest 不符/空目录拒绝零写；
缺 confirm/reason/by/机器身份拒绝零写；draft/archived/unknown 拒绝）；旧回执可查；redeliver 同一回执/版本
新增 seq 且 redelivery_of=旧回执、同 order_digest/files_digest、时间/操作人可不同，旧回执/文件/订单字节不变；
status 最新回执 vs 当前稿 up_to_date|stale（字段 diff path/old/new）|not_delivered；新版本交付后 up_to_date
且旧回执仍可查；V7-04 分支采纳后当前主线切换 → stale + diff，新主线交付后 up_to_date；回执 tamper/链断、
交付文件被改/缺失、订单同 revision 内容被改/历史 revision 快照被改 → verify 失败且旧回执不被改写；
CLI human/JSON/stdin/inline/@manifest、别名 delivery-status；性能、docs CLI §70 / 方案 §10、既有 CLI 回归。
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
from nf_app import delivery_receipt as dr  # noqa: E402
from nf_app.canonical import digest  # noqa: E402
import perf_gate

PLAN = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-08_DELIVERY_RECEIPT_REDELIVERY_TOP_BENCHMARK.md"
RSCHEMA = SCHEMA_DIR / "delivery-receipt" / "nf-delivery-receipt.schema.json"
SSCHEMA = SCHEMA_DIR / "delivery-receipt" / "nf-delivery-status.schema.json"
FX = REPO / "app" / "fixtures" / "delivery-receipt"
AT = "2026-12-18T21:00:00+08:00"
AT_REL = "2026-12-18T21:01:00+08:00"
AT_DEL = "2026-12-18T21:10:00+08:00"
AT_RD = "2026-12-18T21:20:00+08:00"
AT_RD2 = "2026-12-18T21:25:00+08:00"
AT_REV = "2026-12-18T21:30:00+08:00"
AT_EDIT = "2026-12-18T21:31:00+08:00"
AT_REL2 = "2026-12-18T21:32:00+08:00"
AT_DEL2 = "2026-12-18T21:40:00+08:00"
AT_OB = "2026-12-18T21:50:00+08:00"
AT_ADOPT = "2026-12-18T21:51:00+08:00"
AT_CLOSE = "2026-12-18T21:55:00+08:00"
AT_ARCH = "2026-12-18T21:56:00+08:00"
CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
DR_CODES = [f"NF-DLR-{i:03d}" for i in range(1, 12)]
BT = chr(96)


def _cli(root: Path, *args: str, human: bool = False, stdin: bytes | None = None):
    prefix = ("delivery-receipt", "--root", str(root)) if human else ("--json", "delivery-receipt", "--root", str(root))
    return run_cli(*prefix, *args, stdin=stdin)


def _ord(root: Path, *args: str):
    return run_cli("--json", "order", "--root", str(root), *args)


def _ob(root: Path, *args: str):
    return run_cli("--json", "order-branch", "--root", str(root), *args)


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


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _order_path(root: Path, oid: str) -> Path:
    return root / "orders" / f"{oid}.json"


def _base_patch(title: str = "交付测试单") -> dict:
    return {
        "title": title,
        "intent": "交付一个可交付的生产基线",
        "inputs": [{"slot": "brief", "uri": "inputs/a.md", "digest": "a" * 64, "kind": "file"}],
        "recipe": {"id": "rcp_story", "version": "1.2.0", "digest": "c" * 64},
        "parameters": {"audience": "kids", "rounds": 1},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "preflight", "mode": "block"}],
        "tags": ["v1"],
    }


def _make_order(root: Path, oid: str, patch: dict | None = None, *, title: str = "交付测试单", at: str = AT) -> Path:
    p = _base_patch(title)
    for k, v in (patch or {}).items():
        p[k] = copy.deepcopy(v)
    pp = root / f"patch-{oid}.json"
    _write_json(pp, p)
    _ok_res(_ord(root, "new", "--legacy", "--id", oid, "--from", str(pp), "--at", at))
    return _order_path(root, oid)


def _release(root: Path, oid: str, at: str = AT_REL) -> None:
    _ok_res(_ord(root, "release", oid, "--at", at))


def _make_released(root: Path, oid: str, *, state: str = "released", title: str = "交付测试单", at: str = AT,
                   release_at: str = AT_REL) -> Path:
    path = _make_order(root, oid, title=title, at=at)
    _release(root, oid, release_at)
    if state == "closed":
        _ok_res(_ord(root, "close", oid, "--reason", "交付关闭", "--at", AT_CLOSE))
    elif state == "archived":
        _ok_res(_ord(root, "close", oid, "--reason", "交付关闭", "--at", AT_CLOSE))
        _ok_res(_ord(root, "archive", oid, "--at", AT_ARCH))
    elif state != "released":
        raise AssertionError(state)
    return path


def _files(base: Path, spec: dict[str, bytes | str]) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    for rel, content in spec.items():
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            p.write_text(content, encoding="utf-8")
        else:
            p.write_bytes(content)
    return base


def _deliver(root: Path, oid: str, *, directory: Path | None = None, manifest: str | None = None,
             base_dir: Path | None = None, at: str | None = AT_DEL, by: str | None = "human:alice",
             name: str | None = "Alice", role: str | None = None, reason: str | None = "交付原因",
             confirm: bool = True, receiver: str | None = None, note: str | None = None,
             rid: str | None = None, extra: list[str] | None = None, stdin: bytes | None = None):
    args = ["deliver", oid]
    if directory is not None:
        args += ["--dir", str(directory)]
    if manifest is not None:
        args += ["--manifest", manifest]
    if base_dir is not None:
        args += ["--base-dir", str(base_dir)]
    if confirm:
        args += ["--confirm"]
    if reason is not None:
        args += ["--reason", reason]
    if by is not None:
        args += ["--by", by]
    if name is not None:
        args += ["--name", name]
    if role is not None:
        args += ["--role", role]
    if receiver is not None:
        args += ["--receiver", receiver]
    if note is not None:
        args += ["--note", note]
    if rid is not None:
        args += ["--id", rid]
    if at is not None:
        args += ["--at", at]
    if extra:
        args += list(extra)
    return _cli(root, *args, stdin=stdin)


def _redeliver(root: Path, rid: str, *, at: str | None = AT_RD, by: str | None = "human:bob",
               name: str | None = "Bob", role: str | None = None, reason: str | None = "重发补发",
               confirm: bool = True, receiver: str | None = None, note: str | None = None,
               new_rid: str | None = None):
    args = ["redeliver", rid]
    if confirm:
        args += ["--confirm"]
    if reason is not None:
        args += ["--reason", reason]
    if by is not None:
        args += ["--by", by]
    if name is not None:
        args += ["--name", name]
    if role is not None:
        args += ["--role", role]
    if receiver is not None:
        args += ["--receiver", receiver]
    if note is not None:
        args += ["--note", note]
    if new_rid is not None:
        args += ["--id", new_rid]
    if at is not None:
        args += ["--at", at]
    return _cli(root, *args)


def _receipts(root: Path, oid: str) -> list[Path]:
    d = root / "delivery-receipts" / oid
    return sorted(d.glob("*.json")) if d.is_dir() else []


# 1 schema / fixtures / help / error codes
def test_q01_schemas_fixtures_help_error_codes():
    sc = _read(RSCHEMA)
    assert sc["$id"] == "https://ninfenz.dev/app/schema/delivery-receipt/nf-delivery-receipt.schema.json"
    assert sc["additionalProperties"] is False
    for k in ["schema", "id", "seq", "order_id", "order_digest", "order_revision", "order_state_at_delivery",
              "order_snapshot", "files", "files_digest", "source_root", "delivered_at", "delivered_by",
              "reason", "receiver", "note", "redelivery_of", "receipt_digest"]:
        assert k in sc["required"], k
    assert set(sc["properties"]["order_state_at_delivery"]["enum"]) == {"released", "closed"}
    assert sc["$defs"]["principal"]["properties"]["kind"] == {"const": "human"}
    assert set(sc["$defs"]["file"]["required"]) == {"path", "digest", "bytes"}
    st = _read(SSCHEMA)
    assert st["$id"] == "https://ninfenz.dev/app/schema/delivery-receipt/nf-delivery-status.schema.json"
    assert st["additionalProperties"] is False
    for k in ["schema", "order_id", "current_order_digest", "latest_receipt", "state", "changes", "changes_count", "explain"]:
        assert k in st["required"], k
    assert set(st["properties"]["state"]["enum"]) == {"up_to_date", "stale", "not_delivered"}
    assert not (SCHEMA_DIR / "nf-delivery-receipt.schema.json").exists()
    assert not (SCHEMA_DIR / "nf-delivery-status.schema.json").exists()
    va = _read(FX / "valid" / "nf-delivery-receipt-initial.json")
    vr = _read(FX / "valid" / "nf-delivery-receipt-redelivery.json")
    jsonschema.validate(va, sc)
    jsonschema.validate(vr, sc)
    assert dr.validate_record(va) == [] and dr.validate_record(vr) == []
    assert va["seq"] == 1 and va["redelivery_of"] is None
    assert vr["seq"] == 2 and vr["redelivery_of"] == va["id"]
    assert vr["order_digest"] == va["order_digest"] and vr["files_digest"] == va["files_digest"]
    assert vr["files"] == va["files"] and vr["order_snapshot"] == va["order_snapshot"]
    assert vr["delivered_at"] != va["delivered_at"] and vr["delivered_by"] != va["delivered_by"]
    assert dr.record_digest(va) == va["receipt_digest"] and dr.record_digest(vr) == vr["receipt_digest"]
    assert va["receipt_digest"] != vr["receipt_digest"]
    for f, state in (("nf-delivery-status-up-to-date.json", "up_to_date"), ("nf-delivery-status-stale.json", "stale"),
                     ("nf-delivery-status-not-delivered.json", "not_delivered")):
        sdoc = _read(FX / "valid" / f)
        jsonschema.validate(sdoc, st)
        assert dr.validate_status(sdoc) == [], (f, dr.validate_status(sdoc))
        assert sdoc["state"] == state
    stale_fx = _read(FX / "valid" / "nf-delivery-status-stale.json")
    assert any(c["path"] == "$.title" for c in stale_fx["changes"])
    assert all({"path", "kind", "old", "new"} <= set(c) for c in stale_fx["changes"])
    files = sorted((FX / "invalid").glob("*.json"))
    assert len(files) >= 5
    rvalidator = jsonschema.Draft202012Validator(sc)
    svalidator = jsonschema.Draft202012Validator(st)
    for f in files:
        doc = _read(f)
        if f.name.startswith("inv-status-"):
            schema_bad = bool(list(svalidator.iter_errors(doc)))
            issues = dr.validate_status(doc)
        else:
            schema_bad = bool(list(rvalidator.iter_errors(doc)))
            issues = dr.validate_record(doc)
        assert schema_bad or issues, f.name
        if f.name == "inv-bad-receipt-digest.json":
            assert issues and issues[0]["code"] == "NF-DLR-003", issues
        if f.name == "inv-bad-files-digest.json":
            assert issues and issues[0]["code"] == "NF-DLR-003", issues
        if f.name == "inv-bad-snapshot-digest.json":
            assert issues and issues[0]["code"] == "NF-DLR-003", issues
    for code in DR_CODES:
        assert code in CODES, code
        assert CODES[code]["severity"] == "error" and CODES[code]["message"] and CODES[code]["fix"]
    assert all(CODES[c]["exit"] == 3 for c in ["NF-DLR-003", "NF-DLR-006", "NF-DLR-007", "NF-DLR-008", "NF-DLR-009", "NF-DLR-010"])
    assert all(CODES[c]["exit"] in (1, 2) for c in ["NF-DLR-001", "NF-DLR-002", "NF-DLR-004", "NF-DLR-005", "NF-DLR-011"])
    h = run_cli("delivery-receipt", "--help")
    assert h.returncode == 0
    for sub in ("deliver", "redeliver", "list", "show", "status", "verify"):
        assert sub in h.stdout, sub
        sh = run_cli("delivery-receipt", sub, "--help")
        assert sh.returncode == 0 and sub in sh.stdout, sub


# 2 deliver from real directory binds order revision/digest/time/actor/files sha256+bytes; read-only views
def test_q02_deliver_real_directory_binds_order_and_files(tmp_path: Path):
    root = tmp_path / "root"
    p = _make_released(root, "po_del-0001", title="交付绑定测试")
    order_bytes = p.read_bytes()
    odoc = _read(p)
    odigest = digest(odoc)
    out = _files(tmp_path / "deliverables", {
        "result.md": "# 交付结果\n".encode("utf-8"),
        "assets/chart.bin": bytes(range(32)),
        "empty.txt": b"",
    })
    out_tree = _tree(out)
    r = _ok(_deliver(root, "po_del-0001", directory=out, at=AT_DEL, by="human:alice", name="Alice",
                     role="delivery_manager", reason="首次正式交付", receiver="客户A", note="v1 交付"))
    assert r["action"] == "delivered" and r["seq"] == 1 and r["redelivery_of"] is None
    rec = r["receipt"]
    assert rec["schema"] == "nf-delivery-receipt/1"
    assert rec["id"] == r["receipt_id"] and rec["seq"] == 1
    assert rec["order_id"] == "po_del-0001" and rec["order_revision"] == 1 and rec["order_state_at_delivery"] == "released"
    assert rec["order_digest"] == odigest and digest(rec["order_snapshot"]) == odigest
    assert rec["order_snapshot"] == odoc
    assert rec["delivered_at"] == AT_DEL
    assert rec["delivered_by"] == {"id": "human:alice", "kind": "human", "name": "Alice", "role": "delivery_manager"}
    assert rec["reason"] == "首次正式交付" and rec["receiver"] == "客户A" and rec["note"] == "v1 交付"
    paths = [f["path"] for f in rec["files"]]
    assert paths == sorted(paths) == ["assets/chart.bin", "empty.txt", "result.md"]
    for f in rec["files"]:
        raw = (out / f["path"]).read_bytes()
        assert f["digest"] == _sha(raw) and f["bytes"] == len(raw)
        assert "role" not in f
    assert rec["files_digest"] == digest(rec["files"])
    assert rec["source_root"] == str(out.resolve())
    assert rec["redelivery_of"] is None
    assert rec["receipt_digest"] == dr.record_digest(rec)
    assert rec["id"].startswith("dr_") and r["receipt_digest"] == rec["receipt_digest"]
    assert r["order_written"] is False and r["files_written"] is False and r["receipt_written"] is True
    assert r["files_count"] == 3 and r["total_bytes"] == sum(f["bytes"] for f in rec["files"])
    # 回执 append-only 落盘 + 源订单/交付文件逐字节不变
    rp = root / "delivery-receipts" / "po_del-0001" / f"{rec['id']}.json"
    assert rp.is_file() and _read(rp) == rec
    assert rp.read_bytes() == json.dumps(rec, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    assert p.read_bytes() == order_bytes and _tree(out) == out_tree
    # show / list / status / verify
    sh = _ok(_cli(root, "show", rec["id"]))
    assert sh["schema"] == "nf-delivery-receipt-show/1" and sh["verified"] is True and sh["receipt"] == rec
    assert all(sh["checks"].values()) and sh["previous_receipt_id"] is None and sh["next_receipt_id"] is None and sh["chain_length"] == 1
    assert sh["files_check"]["ok"] is True and sh["files_check"]["checked"] == 3
    sho = _ok(_cli(root, "show", "po_del-0001"))
    assert sho["schema"] == "nf-delivery-receipt-order-show/1" and sho["total"] == 1 and sho["verified"] is True
    assert sho["latest_receipt_id"] == rec["id"] and sho["status"]["state"] == "up_to_date"
    st = _ok(_cli(root, "status", "po_del-0001"))
    assert st["schema"] == "nf-delivery-status/1" and st["state"] == "up_to_date"
    assert st["up_to_date"] is True and st["stale"] is False and st["changes"] == [] and st["changes_count"] == 0
    assert st["order_id"] == "po_del-0001" and st["current_order_id"] == "po_del-0001" and st["branch_adopted"] is False
    assert st["current_order_digest"] == odigest and st["current_order_revision"] == 1 and st["current_order_state"] == "released"
    assert st["latest_receipt"]["id"] == rec["id"] and st["latest_receipt"]["seq"] == 1
    assert st["latest_receipt"]["order_digest"] == odigest and st["latest_receipt"]["files_count"] == 3
    assert dr.validate_status(st) == []
    v = _ok(_cli(root, "verify"))
    assert v["verified"] is True and v["total"] == 1 and v["valid_count"] == 1 and v["invalid_count"] == 0
    assert v["receipts"][0]["receipt_id"] == rec["id"] and all(v["receipts"][0]["checks"].values())
    assert _ok(_cli(root, "verify", rec["id"]))["verified"] is True
    assert _ok(_cli(root, "verify", "po_del-0001"))["verified"] is True
    lst = _ok(_cli(root, "list"))
    assert lst["schema"] == "nf-delivery-receipt-list/1" and lst["total"] == 1 and lst["valid_count"] == 1 and lst["invalid_count"] == 0
    assert lst["list_digest"] == _ok(_cli(root, "list"))["list_digest"] and len(lst["list_digest"]) == 64
    s = lst["receipts"][0]
    assert s["receipt_id"] == rec["id"] and s["seq"] == 1 and s["redelivery_of"] is None
    assert s["files_digest"] == rec["files_digest"] and s["files_count"] == 3 and s["total_bytes"] == r["total_bytes"]
    assert _ok(_cli(root, "list", "--order", "po_del-0001"))["total"] == 1
    assert _ok(_cli(root, "list", "--order", "po_other-0001"))["total"] == 0


# 3 manifest (role/digest/bytes) + missing/mismatch/empty/unsafe reject zero-write + inline manifest
def test_q03_manifest_files_and_rejects_invalid_inputs(tmp_path: Path):
    root = tmp_path / "root"
    _make_released(root, "po_manifest-0001")
    out = _files(tmp_path / "files", {"report.md": "# report\n", "data/table.csv": "a,b\n1,2\n"})
    report = (out / "report.md").read_bytes()
    table = (out / "data" / "table.csv").read_bytes()
    man = _write_json(out / "manifest.json", {"files": [
        {"path": "report.md", "digest": _sha(report), "bytes": len(report), "role": "primary"},
        {"path": "data/table.csv", "role": "attachment"},
    ]})
    r = _ok(_deliver(root, "po_manifest-0001", manifest=str(man), reason="清单交付"))
    rec = r["receipt"]
    assert rec["source_root"] == str(out.resolve())
    assert rec["files"] == [
        {"path": "data/table.csv", "digest": _sha(table), "bytes": len(table), "role": "attachment"},
        {"path": "report.md", "digest": _sha(report), "bytes": len(report), "role": "primary"},
    ]
    assert rec["files_digest"] == digest(rec["files"]) and rec["receiver"] is None and rec["note"] is None
    assert r["seq"] == 1 and _ok(_cli(root, "verify"))["verified"] is True
    # 另一个已发布订单：逐项非法入口拒绝且零写
    p = _make_released(root, "po_files-0001")
    ob = p.read_bytes()
    before = _tree(root)
    cases = [
        ("missing", json.dumps([{"path": "nope.txt"}]), None, "NF-DLR-008"),
        ("digest", json.dumps([{"path": "report.md", "digest": "0" * 64}]), None, "NF-DLR-008"),
        ("bytes", json.dumps([{"path": "report.md", "bytes": 1}]), None, "NF-DLR-008"),
        ("unsafe", json.dumps([{"path": "../escape.txt"}]), None, "NF-DLR-008"),
        ("abs", json.dumps([{"path": str(out / "report.md")}]), None, "NF-DLR-008"),
        ("dup", json.dumps([{"path": "report.md"}, {"path": "report.md"}]), None, "NF-DLR-008"),
        ("empty-list", json.dumps([]), None, "NF-DLR-008"),
        ("bad-manifest-shape", json.dumps({"nope": 1}), None, "NF-DLR-011"),
        ("unknown-field", json.dumps([{"path": "report.md", "sha": "x"}]), None, "NF-DLR-011"),
        ("missing-path", json.dumps([{"role": "primary"}]), None, "NF-DLR-011"),
        ("bad-digest-type", json.dumps([{"path": "report.md", "digest": "xyz"}]), None, "NF-DLR-011"),
    ]
    for label, manifest, base, code in cases:
        e = _err(_deliver(root, "po_files-0001", manifest=manifest, base_dir=out), code)
        assert e["error"].get("message") and label
    # digest 不符的 result 带 expected/actual 证据
    e = _err(_deliver(root, "po_files-0001", manifest=json.dumps([{"path": "report.md", "digest": "0" * 64}]), base_dir=out), "NF-DLR-008")
    assert e["result"]["expected_digest"] == "0" * 64 and e["result"]["actual_digest"] == _sha(report)
    assert e["result"]["receipt_written"] is False
    # 空目录 / 不存在目录 / 无入口 / 两个入口同时给
    empty = tmp_path / "empty-dir"
    empty.mkdir()
    _err(_deliver(root, "po_files-0001", directory=empty), "NF-DLR-008")
    _err(_deliver(root, "po_files-0001", directory=tmp_path / "no-such-dir"), "NF-DLR-008")
    _err(_deliver(root, "po_files-0001"), "NF-DLR-011")
    _err(_deliver(root, "po_files-0001", directory=out, manifest=str(man)), "NF-DLR-011")
    # 内联 JSON manifest + --base-dir 成功；之前全部失败零写
    assert _tree(root) == before and p.read_bytes() == ob
    r2 = _ok(_deliver(root, "po_files-0001", manifest=json.dumps([{"path": "report.md", "role": "primary"}]), base_dir=out, at=AT_DEL))
    assert r2["seq"] == 1 and r2["receipt"]["files"] == [{"path": "report.md", "digest": _sha(report), "bytes": len(report), "role": "primary"}]
    assert _ok(_cli(root, "verify"))["total"] == 2 and _ok(_cli(root, "verify"))["verified"] is True


# 4 gate (confirm/reason/by/non-human/at) + draft/archived/unknown reject zero-write; closed deliverable
def test_q04_gate_and_order_state_rejections_zero_write(tmp_path: Path):
    root = tmp_path / "root"
    _make_order(root, "po_draft-0001")
    _make_released(root, "po_ok-0001")
    _make_released(root, "po_arch-0001", state="archived")
    _make_released(root, "po_closed-0001", state="closed")
    out = _files(tmp_path / "deliverables", {"report.md": "交付内容\n"})
    out_tree = _tree(out)
    before = _tree(root)
    # 不可交付订单
    e = _err(_deliver(root, "po_draft-0001", directory=out), "NF-DLR-005")
    assert e["result"]["state"] == "draft" and e["result"]["receipt_written"] is False
    e = _err(_deliver(root, "po_arch-0001", directory=out), "NF-DLR-005")
    assert e["result"]["state"] == "archived"
    _err(_deliver(root, "po_missing-0001", directory=out), "NF-DLR-004")
    _err(_deliver(root, "badid", directory=out), "NF-DLR-004")
    # 确认门
    g = [
        dict(confirm=False), dict(reason=""), dict(reason="   "), dict(by=None), dict(by=""), dict(by="human:"),
        dict(by="ai:gpt"), dict(by="bot:auto"), dict(by="agent:worker"), dict(by="machine:ci"), dict(at=""),
        dict(reason=None, extra=["--reason", ""]),
    ]
    for kw in g:
        kw = dict(kw)
        extra = kw.pop("extra", None)
        e = _err(_deliver(root, "po_ok-0001", directory=out, extra=extra, **kw), "NF-DLR-006")
        assert e["result"]["receipt_written"] is False
    assert _tree(root) == before and _tree(out) == out_tree
    assert not (root / "delivery-receipts").exists()
    # closed 可交付（已交付关闭）；released 正常交付；绑定 state_at_delivery
    r_closed = _ok(_deliver(root, "po_closed-0001", directory=out, at=AT_DEL, reason="closed 交付"))
    assert r_closed["order_state_at_delivery"] == "closed" and r_closed["receipt"]["order_state_at_delivery"] == "closed"
    r_ok = _ok(_deliver(root, "po_ok-0001", directory=out, at=AT_DEL))
    assert r_ok["seq"] == 1 and r_ok["order_state_at_delivery"] == "released"
    assert _ok(_cli(root, "status", "po_closed-0001"))["state"] == "up_to_date"
    assert _ok(_cli(root, "status", "po_ok-0001"))["state"] == "up_to_date"
    assert _ok(_cli(root, "status", "po_draft-0001"))["state"] == "not_delivered"
    assert _ok(_cli(root, "verify"))["verified"] is True and _ok(_cli(root, "verify"))["total"] == 2
    assert out_tree == _tree(out)


# 5 multiple versions: new deliver new seq, old receipt stays byte-identical & queryable; verify old ref
def test_q05_new_version_delivery_keeps_old_receipt_queryable(tmp_path: Path):
    root = tmp_path / "root"
    p = _make_released(root, "po_hist-0001", title="历史版本测试")
    v1 = _files(tmp_path / "v1", {"report.md": "第一版\n", "notes.txt": "v1 notes"})
    r1 = _ok(_deliver(root, "po_hist-0001", directory=v1, at=AT_DEL, reason="交付 v1"))
    rec1 = r1["receipt"]
    rec1_path = root / "delivery-receipts" / "po_hist-0001" / f"{rec1['id']}.json"
    rec1_bytes = rec1_path.read_bytes()
    # 新 revision：revise → edit → release，交付 v2
    _ok_res(_ord(root, "revise", "po_hist-0001", "--at", AT_REV))
    patch = _write_json(tmp_path / "edit2.json", {"title": "历史版本测试 v2", "parameters": {"audience": "adults", "rounds": 2}})
    _ok_res(_ord(root, "edit", "po_hist-0001", "--from", str(patch), "--at", AT_EDIT))
    _release(root, "po_hist-0001", AT_REL2)
    doc2 = _read(p)
    assert doc2["revision"] == 2 and doc2["state"] == "released"
    # 旧回执先仍可查（即使尚未交付新版：当前稿 stale）
    st = _ok(_cli(root, "status", "po_hist-0001"))
    assert st["state"] == "stale" and st["latest_receipt"]["id"] == rec1["id"]
    assert any(c["path"] == "$.title" and c["old"] == "历史版本测试" and c["new"] == "历史版本测试 v2" for c in st["changes"])
    assert _ok(_cli(root, "show", rec1["id"]))["verified"] is True
    v2 = _files(tmp_path / "v2", {"report.md": "第二版\n", "notes.txt": "v2 notes", "extra/data.bin": b"\x00\x01\x02"})
    r2 = _ok(_deliver(root, "po_hist-0001", directory=v2, at=AT_DEL2, reason="交付 v2"))
    rec2 = r2["receipt"]
    assert rec2["seq"] == 2 and rec2["redelivery_of"] is None and rec2["id"] != rec1["id"]
    assert rec2["order_digest"] == digest(doc2) and rec2["order_revision"] == 2
    assert rec2["files_digest"] != rec1["files_digest"] and len(rec2["files"]) == 3
    assert rec1_path.read_bytes() == rec1_bytes  # 旧回执逐字节保留
    # 新交付后 up_to_date；旧回执仍可查/可 verify
    st2 = _ok(_cli(root, "status", "po_hist-0001"))
    assert st2["state"] == "up_to_date" and st2["latest_receipt"]["id"] == rec2["id"] and st2["latest_receipt"]["seq"] == 2
    sh1 = _ok(_cli(root, "show", rec1["id"]))
    assert sh1["verified"] is True and sh1["receipt"] == rec1 and sh1["next_receipt_id"] == rec2["id"] and sh1["chain_length"] == 2
    sh2 = _ok(_cli(root, "show", rec2["id"]))
    assert sh2["verified"] is True and sh2["previous_receipt_id"] == rec1["id"] and sh2["next_receipt_id"] is None
    v = _ok(_cli(root, "verify", rec1["id"]))
    assert v["verified"] is True and v["total"] == 2 and v["valid_count"] == 2
    assert _ok(_cli(root, "verify"))["total"] == 2 and _ok(_cli(root, "verify", "po_hist-0001"))["verified"] is True
    lst = _ok(_cli(root, "list", "--order", "po_hist-0001"))
    assert [s["receipt_id"] for s in lst["receipts"]] == [rec1["id"], rec2["id"]]
    assert [s["seq"] for s in lst["receipts"]] == [1, 2] and lst["invalid_count"] == 0


# 6 redeliver same receipt: new seq/redelivery_of/same binding/files; old receipt/files/order bytes unchanged
def test_q06_redeliver_same_version_appends_only(tmp_path: Path):
    root = tmp_path / "root"
    p = _make_released(root, "po_red-0001", title="再交付测试")
    out = _files(tmp_path / "deliverables", {"report.md": "交付正文\n", "assets/a.bin": bytes(range(16))})
    order_bytes = p.read_bytes()
    out_tree = _tree(out)
    r1 = _ok(_deliver(root, "po_red-0001", directory=out, at=AT_DEL, by="human:alice", name="Alice",
                     reason="首次交付", receiver="客户A", note="首次"))
    rec1 = r1["receipt"]
    rec1_path = root / "delivery-receipts" / "po_red-0001" / f"{rec1['id']}.json"
    rec1_bytes = rec1_path.read_bytes()
    r2 = _ok(_redeliver(root, rec1["id"], at=AT_RD, by="human:bob", name="Bob", role="release_manager",
                        reason="客户未收到，重发", note="重发备注"))
    rec2 = r2["receipt"]
    assert r2["action"] == "redelivered" and rec2["seq"] == 2 and rec2["redelivery_of"] == rec1["id"]
    assert rec2["id"] != rec1["id"] and r2["receipt_digest"] == rec2["receipt_digest"] != rec1["receipt_digest"]
    for k in ("order_id", "order_digest", "order_revision", "order_state_at_delivery", "order_snapshot", "files", "files_digest", "source_root"):
        assert rec2[k] == rec1[k], k
    assert rec2["delivered_at"] == AT_RD != rec1["delivered_at"]
    assert rec2["delivered_by"] == {"id": "human:bob", "kind": "human", "name": "Bob", "role": "release_manager"}
    assert rec2["delivered_by"] != rec1["delivered_by"]
    assert rec2["reason"] == "客户未收到，重发" and rec2["note"] == "重发备注" and rec2["receiver"] == "客户A"
    assert r2["order_written"] is False and r2["files_written"] is False and r2["old_receipt_written"] is False
    assert r2["redelivered_from"] == rec1["id"] and r2["source_receipt_digest"] == rec1["receipt_digest"]
    rec2_path = root / "delivery-receipts" / "po_red-0001" / f"{rec2['id']}.json"
    assert rec2_path.is_file() and _read(rec2_path) == rec2
    # 只新增文件：旧回执/订单/交付文件逐字节不变
    assert rec1_path.read_bytes() == rec1_bytes
    assert p.read_bytes() == order_bytes
    assert _tree(out) == out_tree
    assert len(_receipts(root, "po_red-0001")) == 2
    # 旧回执仍可查，链前后指针正确
    sh1 = _ok(_cli(root, "show", rec1["id"]))
    assert sh1["receipt"] == rec1 and sh1["verified"] is True and sh1["next_receipt_id"] == rec2["id"]
    assert sh1["checks"]["order_binding"] is True and sh1["checks"]["files"] is True
    sh2 = _ok(_cli(root, "show", rec2["id"]))
    assert sh2["receipt"] == rec2 and sh2["verified"] is True and sh2["previous_receipt_id"] == rec1["id"]
    assert sh2["next_receipt_id"] is None and sh2["chain_length"] == 2
    # latest pointer moves to the new receipt
    st = _ok(_cli(root, "status", "po_red-0001"))
    assert st["state"] == "up_to_date" and st["latest_receipt"]["id"] == rec2["id"] and st["latest_receipt"]["seq"] == 2
    assert st["latest_receipt"]["redelivery_of"] == rec1["id"] and st["up_to_date"] is True
    v = _ok(_cli(root, "verify"))
    assert v["verified"] is True and v["total"] == 2 and v["valid_count"] == 2 and v["invalid_count"] == 0
    assert all(all(e["checks"].values()) for e in v["receipts"])
    lst = _ok(_cli(root, "list"))
    assert lst["total"] == 2 and lst["invalid_count"] == 0
    assert {s["redelivery_of"] for s in lst["receipts"]} == {None, rec1["id"]}
    # 同一旧回执可再次重发：seq 3 仍 redelivery_of=rec1，旧回执字节仍不变
    r3 = _ok(_redeliver(root, rec1["id"], at=AT_RD2, by="human:carol", name="Carol", reason="再次补发"))
    rec3 = r3["receipt"]
    assert rec3["seq"] == 3 and rec3["redelivery_of"] == rec1["id"] and rec3["files_digest"] == rec1["files_digest"]
    assert rec3["order_digest"] == rec1["order_digest"] and r3["old_receipt_written"] is False
    assert rec1_path.read_bytes() == rec1_bytes and p.read_bytes() == order_bytes and _tree(out) == out_tree
    assert _ok(_cli(root, "verify"))["verified"] is True and _ok(_cli(root, "verify"))["total"] == 3
    assert _ok(_cli(root, "show", rec1["id"]))["next_receipt_id"] == rec2["id"]
    assert _ok(_cli(root, "show", rec2["id"]))["next_receipt_id"] == rec3["id"]
    st3 = _ok(_cli(root, "status", "po_red-0001"))
    assert st3["latest_receipt"]["id"] == rec3["id"] and st3["latest_receipt"]["seq"] == 3 and st3["state"] == "up_to_date"


# 7 redeliver refusals: gate / refs / duplicate id / tampered files or old receipt; restored works; old version after advance
def test_q07_redeliver_refusals_zero_write_and_old_version_after_advance(tmp_path: Path):
    root = tmp_path / "root"
    p = _make_released(root, "po_refuse-0001", title="拒绝测试")
    out = _files(tmp_path / "deliverables", {"report.md": "原文\n", "extra.txt": "x"})
    rec1 = _ok(_deliver(root, "po_refuse-0001", directory=out, at=AT_DEL))["receipt"]
    rec1_path = root / "delivery-receipts" / "po_refuse-0001" / f"{rec1['id']}.json"
    rec1_bytes = rec1_path.read_bytes()
    before = _tree(root)
    # 确认门
    for kw in (dict(confirm=False), dict(reason=""), dict(reason="  "), dict(by=None), dict(by="bot:x"), dict(at="")):
        e = _err(_redeliver(root, rec1["id"], **kw), "NF-DLR-006")
        assert e["result"]["receipt_written"] is False
    # 引用/参数/重复 id
    _err(_redeliver(root, "badref"), "NF-DLR-011")
    _err(_redeliver(root, "dr_0000000000000000"), "NF-DLR-002")
    e = _err(_redeliver(root, rec1["id"], new_rid=rec1["id"]), "NF-DLR-007")
    assert e["result"]["receipt_written"] is False
    assert _tree(root) == before
    # 交付文件被改 → 重发拒绝 008 零写，旧回执字节不变
    original = (out / "report.md").read_bytes()
    (out / "report.md").write_bytes(original + b"tampered")
    e = _err(_redeliver(root, rec1["id"]), "NF-DLR-008")
    fc = e["result"]["files_check"]
    assert fc["ok"] is False and fc["mismatches"][0]["path"] == "report.md" and fc["mismatches"][0]["reason"] == "digest_mismatch"
    assert e["result"]["old_receipt_unchanged"] is True
    assert len(_receipts(root, "po_refuse-0001")) == 1 and rec1_path.read_bytes() == rec1_bytes
    (out / "report.md").write_bytes(original)
    # 交付文件缺失 → 008 missing
    (out / "extra.txt").unlink()
    e = _err(_redeliver(root, rec1["id"]), "NF-DLR-008")
    assert e["result"]["files_check"]["mismatches"][0]["reason"] == "missing" and e["result"]["files_check"]["mismatches"][0]["path"] == "extra.txt"
    assert len(_receipts(root, "po_refuse-0001")) == 1
    (out / "extra.txt").write_text("x", encoding="utf-8")
    # 旧回执被改 → 003 零写；恢复后再重发成功
    bad = _read(rec1_path)
    bad["reason"] = "被改"
    _write_json(rec1_path, bad)
    _err(_redeliver(root, rec1["id"]), "NF-DLR-003")
    assert len(_receipts(root, "po_refuse-0001")) == 1
    rec1_path.write_bytes(rec1_bytes)
    r2 = _ok(_redeliver(root, rec1["id"], at=AT_RD))
    assert r2["seq"] == 2 and r2["receipt"]["redelivery_of"] == rec1["id"] and rec1_path.read_bytes() == rec1_bytes
    assert _ok(_cli(root, "verify"))["verified"] is True
    # 订单推进到新版本后仍可重发旧回执（同一版本/同一文件）；最新回执指向旧版本 → status stale
    _ok_res(_ord(root, "revise", "po_refuse-0001", "--at", AT_REV))
    patch = _write_json(tmp_path / "edit.json", {"title": "拒绝测试 v2"})
    _ok_res(_ord(root, "edit", "po_refuse-0001", "--from", str(patch), "--at", AT_EDIT))
    _release(root, "po_refuse-0001", AT_REL2)
    order_bytes_after_release = p.read_bytes()
    r3 = _ok(_redeliver(root, rec1["id"], at=AT_RD2, by="human:carol", name="Carol", reason="补发已交付的旧版"))
    assert r3["seq"] == 3 and r3["receipt"]["redelivery_of"] == rec1["id"]
    assert r3["receipt"]["order_revision"] == 1 and r3["receipt"]["order_digest"] == rec1["order_digest"]
    st = _ok(_cli(root, "status", "po_refuse-0001"))
    assert st["state"] == "stale" and st["latest_receipt"]["id"] == r3["receipt"]["id"] and st["latest_receipt"]["order_revision"] == 1
    assert st["current_order_revision"] == 2
    assert any(c["path"] == "$.title" and c["old"] == "拒绝测试" and c["new"] == "拒绝测试 v2" for c in st["changes"])
    assert p.read_bytes() == order_bytes_after_release
    assert _ok(_cli(root, "verify"))["verified"] is True and _ok(_cli(root, "verify"))["total"] == 3


# 8 status: not_delivered -> up_to_date -> stale with field diff -> new deliver up_to_date; redeliver old makes stale again
def test_q08_status_latest_vs_current_diff_paths_old_new(tmp_path: Path):
    root = tmp_path / "root"
    _make_released(root, "po_none-0001")
    _make_released(root, "po_status-0001", title="状态测试单")
    # 无回执：not_delivered，不把当前稿当已交付
    nd = _ok(_cli(root, "status", "po_none-0001"))
    assert nd["schema"] == "nf-delivery-status/1" and nd["state"] == "not_delivered"
    assert nd["latest_receipt"] is None and nd["up_to_date"] is False and nd["stale"] is False
    assert nd["changes"] == [] and nd["changes_count"] == 0 and nd["explain"]
    assert dr.validate_status(nd) == []
    assert nd["current_order_digest"] == digest(_read(_order_path(root, "po_none-0001")))
    _err(_cli(root, "verify", "po_none-0001"), "NF-DLR-002")
    # 首次交付 → up_to_date
    v1 = _files(tmp_path / "v1", {"report.md": "状态 v1\n"})
    rec1 = _ok(_deliver(root, "po_status-0001", directory=v1, at=AT_DEL))["receipt"]
    up = _ok(_cli(root, "status", "po_status-0001"))
    assert up["state"] == "up_to_date" and up["up_to_date"] is True and up["stale"] is False
    assert up["latest_receipt"]["id"] == rec1["id"] and up["changes"] == [] and up["changes_count"] == 0
    # 当前稿变化：revise → edit（未 release，当前稿为 draft revision 2）
    _ok_res(_ord(root, "revise", "po_status-0001", "--at", AT_REV))
    patch = _write_json(tmp_path / "edit.json", {
        "title": "状态测试单 第二稿", "parameters": {"audience": "adults", "rounds": 3}, "tags": ["v2"],
    })
    _ok_res(_ord(root, "edit", "po_status-0001", "--from", str(patch), "--at", AT_EDIT))
    cur_doc = _read(_order_path(root, "po_status-0001"))
    assert cur_doc["revision"] == 2 and cur_doc["state"] == "draft"
    st = _ok(_cli(root, "status", "po_status-0001"))
    assert st["state"] == "stale" and st["stale"] is True and st["up_to_date"] is False
    assert st["latest_receipt"]["id"] == rec1["id"] and st["latest_receipt"]["seq"] == 1
    assert st["current_order_revision"] == 2 and st["current_order_state"] == "draft"
    assert st["current_order_digest"] == digest(cur_doc) != rec1["order_digest"]
    assert st["changes_count"] == len(st["changes"]) and len(st["changes"]) > 0
    by_path = {c["path"]: c for c in st["changes"]}
    assert by_path["$.title"] == {"path": "$.title", "field": "title", "kind": "changed", "old": "状态测试单", "new": "状态测试单 第二稿"}
    assert by_path["$.parameters.audience"]["old"] == "kids" and by_path["$.parameters.audience"]["new"] == "adults"
    assert by_path["$.parameters.audience"]["kind"] == "changed"
    assert by_path["$.parameters.rounds"]["old"] == 1 and by_path["$.parameters.rounds"]["new"] == 3
    assert by_path["$.tags[0]"]["old"] == "v1" and by_path["$.tags[0]"]["new"] == "v2"
    assert by_path["$.revision"]["old"] == 1 and by_path["$.revision"]["new"] == 2
    assert by_path["$.state"]["old"] == "released" and by_path["$.state"]["new"] == "draft"
    assert all({"path", "field", "kind", "old", "new"} <= set(c) for c in st["changes"])
    assert all(c["field"] == c["path"][2:].split(".")[0].split("[")[0] for c in st["changes"])
    assert "stale" in st["explain"] and rec1["id"] in st["explain"]
    assert dr.validate_status(st) == []
    # 旧回执仍可查/verify（历史 revision 快照 r1 与回执 order_digest 一致）
    assert _ok(_cli(root, "show", rec1["id"]))["verified"] is True
    assert _ok(_cli(root, "verify", rec1["id"]))["verified"] is True
    # release rev2 → 交付 v2 → up_to_date；旧回执仍可查且字节不变
    _release(root, "po_status-0001", AT_REL2)
    rec1_path = root / "delivery-receipts" / "po_status-0001" / f"{rec1['id']}.json"
    rec1_bytes = rec1_path.read_bytes()
    v2 = _files(tmp_path / "v2", {"report.md": "状态 v2\n"})
    rec2 = _ok(_deliver(root, "po_status-0001", directory=v2, at=AT_DEL2, reason="v2 交付"))["receipt"]
    assert rec2["seq"] == 2 and rec2["order_revision"] == 2 and rec2["redelivery_of"] is None
    st2 = _ok(_cli(root, "status", "po_status-0001"))
    assert st2["state"] == "up_to_date" and st2["latest_receipt"]["id"] == rec2["id"] and st2["changes"] == []
    assert rec1_path.read_bytes() == rec1_bytes
    assert _ok(_cli(root, "show", rec1["id"]))["verified"] is True
    vv = _ok(_cli(root, "verify", "po_status-0001"))
    assert vv["verified"] is True and vv["total"] == 2 and vv["valid_count"] == 2
    # 重发旧版本回执 → 最新回执回到旧版本绑定 → 再次 stale（旧交付 vs 当前 rev2），旧回执仍可查
    rec3 = _ok(_redeliver(root, rec1["id"], at=AT_RD2, by="human:carol", name="Carol", reason="补发旧版"))["receipt"]
    assert rec3["seq"] == 3 and rec3["redelivery_of"] == rec1["id"] and rec3["order_revision"] == 1
    st3 = _ok(_cli(root, "status", "po_status-0001"))
    assert st3["state"] == "stale" and st3["latest_receipt"]["id"] == rec3["id"] and st3["latest_receipt"]["order_revision"] == 1
    assert st3["current_order_revision"] == 2
    assert any(c["path"] == "$.title" and c["old"] == "状态测试单" and c["new"] == "状态测试单 第二稿" for c in st3["changes"])
    assert rec1_path.read_bytes() == rec1_bytes
    assert _ok(_cli(root, "verify"))["verified"] is True and _ok(_cli(root, "verify"))["total"] == 3


# 9 V7-04 branch adoption changes current main -> stale + diff; new main release+deliver -> up_to_date from either main id
def test_q09_branch_adoption_current_main_and_redelivery_binding(tmp_path: Path):
    root = tmp_path / "root"
    p_main = _make_released(root, "po_main-0001", title="主线交付单")
    v1 = _files(tmp_path / "v1", {"report.md": "主线 v1\n"})
    rec1 = _ok(_deliver(root, "po_main-0001", directory=v1, at=AT_DEL))["receipt"]
    up = _ok(_cli(root, "status", "po_main-0001"))
    assert up["state"] == "up_to_date" and up["branch_adopted"] is False and up["current_order_id"] == "po_main-0001"
    # what-if 支线（未采纳）：主线状态不受影响
    ov = json.dumps({"title": "支线交付单", "parameters": {"audience": "adults", "rounds": 2}}, ensure_ascii=False)
    created = _ok(_ob(root, "create", "--from", "po_main-0001", "--overrides", ov, "--by", "human:alice",
                      "--at", AT_OB, "--confirm"))
    bid = created["branch_id"]
    boid = created["order_id"]
    assert created["branch"]["branch_order_id"] == boid and boid != "po_main-0001"
    up_before = _ok(_cli(root, "status", "po_main-0001"))
    assert up_before["state"] == "up_to_date" and up_before["current_order_id"] == "po_main-0001" and up_before["branch_adopted"] is False
    # 采纳 → 当前主线指针移到支线订单；最新交付仍绑定旧主线版本 → stale + 字段 diff（title/parameters 等）
    _ok(_ob(root, "adopt", bid, "--reason", "采纳新主线", "--by", "human:alice", "--at", AT_ADOPT, "--confirm"))
    st = _ok(_cli(root, "status", "po_main-0001"))
    assert st["state"] == "stale" and st["stale"] is True and st["branch_adopted"] is True
    assert st["order_id"] == "po_main-0001" and st["current_order_id"] == boid
    assert st["latest_receipt"]["id"] == rec1["id"] and st["latest_receipt"]["order_id"] == "po_main-0001"
    bdoc = _read(_order_path(root, boid))
    assert st["current_order_digest"] == digest(bdoc)
    by_path = {c["path"]: c for c in st["changes"]}
    assert by_path["$.title"]["old"] == "主线交付单" and by_path["$.title"]["new"] == "支线交付单"
    assert by_path["$.parameters.audience"]["old"] == "kids" and by_path["$.parameters.audience"]["new"] == "adults"
    assert by_path["$.parameters.rounds"]["old"] == 1 and by_path["$.parameters.rounds"]["new"] == 2
    assert dr.validate_status(st) == []
    # 新当前主线（支线订单 draft）无自己的回执：按主线最新交付（旧主线）比较 → stale（不是已交付）
    st_b = _ok(_cli(root, "status", boid))
    assert st_b["state"] == "stale" and st_b["branch_adopted"] is True and st_b["current_order_id"] == boid
    assert st_b["latest_receipt"]["id"] == rec1["id"] and any(c["path"] == "$.title" for c in st_b["changes"])
    # draft 不可交付；release 后交付新主线
    _err(_deliver(root, boid, directory=v1), "NF-DLR-005")
    _release(root, boid, AT_REL2)
    v2 = _files(tmp_path / "v2", {"report.md": "支线 v2\n", "cover.txt": "cover"})
    r2 = _ok(_deliver(root, boid, directory=v2, at=AT_DEL2, reason="新主线交付"))
    rec2 = r2["receipt"]
    assert rec2["seq"] == 1 and rec2["order_id"] == boid and rec2["order_digest"] == digest(_read(_order_path(root, boid)))
    assert rec2["order_revision"] == 1 and rec2["files_digest"] != rec1["files_digest"]
    # 无论查旧主线 id 还是新主线 id，最新交付都是 rec2 且 up_to_date
    for ref in ("po_main-0001", boid):
        s = _ok(_cli(root, "status", ref))
        assert s["state"] == "up_to_date" and s["current_order_id"] == boid and s["branch_adopted"] is True
        assert s["latest_receipt"]["id"] == rec2["id"] and s["latest_receipt"]["order_id"] == boid and s["changes"] == []
    # 旧回执仍可查/verify；两订单链各自完整
    assert _ok(_cli(root, "show", rec1["id"]))["verified"] is True
    assert _ok(_cli(root, "show", rec2["id"]))["verified"] is True
    v = _ok(_cli(root, "verify"))
    assert v["verified"] is True and v["total"] == 2 and v["valid_count"] == 2 and v["invalid_count"] == 0
    assert p_main.read_bytes() == _order_path(root, "po_main-0001").read_bytes()


# 10 receipt tamper / chain tamper: verify fail-closed 003; list invalid[]; show/status fail; restore passes
def test_q10_receipt_and_chain_tamper_detected(tmp_path: Path):
    root = tmp_path / "root"
    _make_released(root, "po_tamper-0001")
    out = _files(tmp_path / "deliverables", {"report.md": "回执防篡改\n"})
    rec1 = _ok(_deliver(root, "po_tamper-0001", directory=out, at=AT_DEL))["receipt"]
    rec2 = _ok(_redeliver(root, rec1["id"], at=AT_RD))["receipt"]
    assert _ok(_cli(root, "verify"))["verified"] is True
    rp1 = root / "delivery-receipts" / "po_tamper-0001" / f"{rec1['id']}.json"
    rp2 = root / "delivery-receipts" / "po_tamper-0001" / f"{rec2['id']}.json"
    b1, b2 = rp1.read_bytes(), rp2.read_bytes()
    # 改回执内容但不重算 receipt_digest → 003
    bad = _read(rp1)
    bad["reason"] = "被悄悄改写"
    _write_json(rp1, bad)
    e = _err(_cli(root, "verify"), "NF-DLR-003")
    assert e["result"]["verified"] is False and e["result"]["invalid_count"] >= 1
    assert any(i["code"] == "NF-DLR-003" and i.get("receipt_id") == rec1["id"] for i in e["result"]["issues"])
    assert e["result"]["receipts"] and any(not x["verified"] for x in e["result"]["receipts"])
    _err(_cli(root, "verify", rec1["id"]), "NF-DLR-003")
    _err(_cli(root, "verify", "po_tamper-0001"), "NF-DLR-003")
    _err(_cli(root, "show", rec1["id"]), "NF-DLR-003")
    _err(_cli(root, "show", "po_tamper-0001"), "NF-DLR-003")
    _err(_cli(root, "status", "po_tamper-0001"), "NF-DLR-003")
    lst = _ok(_cli(root, "list"))
    assert lst["invalid_count"] >= 1 and any(i["error"]["code"] == "NF-DLR-003" and i.get("receipt_id") == rec1["id"] for i in lst["invalid"])
    assert rp2.read_bytes() == b2  # 坏记录不污染其它回执
    rp1.write_bytes(b1)
    assert _ok(_cli(root, "verify"))["verified"] is True
    # 改文件清单 digest（files_digest 不符）不重算 → 003
    bad = _read(rp2)
    bad["files"][0]["digest"] = "0" * 64
    _write_json(rp2, bad)
    e = _err(_cli(root, "verify", rec2["id"]), "NF-DLR-003")
    assert any(i["code"] == "NF-DLR-003" for i in e["result"]["issues"])
    assert _ok(_cli(root, "list"))["invalid_count"] >= 1
    rp2.write_bytes(b2)
    assert _ok(_cli(root, "verify"))["verified"] is True
    # 链篡改：把 rec2.seq 改成 5 并重算 receipt_digest（记录自身合法）→ seq 1..N 断裂 003
    bad = _read(rp2)
    bad["seq"] = 5
    bad["receipt_digest"] = dr.record_digest(bad)
    _write_json(rp2, bad)
    e = _err(_cli(root, "verify"), "NF-DLR-003")
    assert any("seq" in i["path"] and i["code"] == "NF-DLR-003" for i in e["result"]["issues"]), e["result"]["issues"]
    _err(_cli(root, "status", "po_tamper-0001"), "NF-DLR-003")
    lst = _ok(_cli(root, "list"))
    assert any(i["kind"] == "chain" and i["error"]["code"] == "NF-DLR-003" for i in lst["invalid"]), lst["invalid"]
    rp2.write_bytes(b2)
    # 链篡改：redelivery_of 指向不存在的旧回执（重算 receipt_digest 使其自身合法）→ 003
    bad = _read(rp2)
    bad["redelivery_of"] = "dr_ffffffffffffffff"
    bad["receipt_digest"] = dr.record_digest(bad)
    _write_json(rp2, bad)
    e = _err(_cli(root, "verify"), "NF-DLR-003")
    assert any(i["path"] == "$.redelivery_of" for i in e["result"]["issues"])
    rp2.write_bytes(b2)
    # 文件名与 id 不符
    wrong = rp1.parent / "dr_aaaaaaaaaaaaaaaa.json"
    rp1.rename(wrong)
    _err(_cli(root, "verify"), "NF-DLR-003")
    wrong.rename(rp1)
    assert _ok(_cli(root, "verify"))["verified"] is True and _ok(_cli(root, "verify"))["total"] == 2
    assert rp1.read_bytes() == b1 and rp2.read_bytes() == b2
    # 改变存储根后回执仍在不同路径可查（旧回执不被重写）→ 已由字节一致证明


# 11 delivered file tamper/missing: verify 008, show verified=false (receipt bytes unchanged), redeliver refused; --dir override
def test_q11_file_tamper_missing_detected_receipt_not_rewritten(tmp_path: Path):
    root = tmp_path / "root"
    _make_released(root, "po_files-0001")
    out = _files(tmp_path / "deliverables", {"report.md": "被保护的文件\n", "assets/chart.bin": bytes(range(24))})
    rec1 = _ok(_deliver(root, "po_files-0001", directory=out, at=AT_DEL))["receipt"]
    rec2 = _ok(_redeliver(root, rec1["id"], at=AT_RD))["receipt"]
    assert _ok(_cli(root, "verify"))["verified"] is True
    rp1 = root / "delivery-receipts" / "po_files-0001" / f"{rec1['id']}.json"
    rp2 = root / "delivery-receipts" / "po_files-0001" / f"{rec2['id']}.json"
    b1, b2 = rp1.read_bytes(), rp2.read_bytes()
    original = (out / "report.md").read_bytes()
    # 被改：verify → 008 exit 3，两份回执都报 digest_mismatch，回执 Byte 不变
    (out / "report.md").write_bytes(original + b"hacked")
    hacked_digest = _sha(original + b"hacked")
    e = _err(_cli(root, "verify"), "NF-DLR-008")
    rep = e["result"]
    assert rep["verified"] is False and rep["invalid_count"] == 2 and rep["valid_count"] == 0
    assert all(any(m["path"] == "report.md" and m["reason"] == "digest_mismatch" for m in x["files_check"]["mismatches"]) for x in rep["receipts"])
    m0 = next(m for m in rep["receipts"][0]["files_check"]["mismatches"] if m["path"] == "report.md")
    assert m0["actual_digest"] == hacked_digest and m0["expected_digest"] == _sha(original)
    assert any(i["code"] == "NF-DLR-008" and "report.md" in str(i.get("path")) for i in rep["issues"])
    assert rep["receipts"][0]["checks"]["files"] is False and rep["receipts"][0]["checks"]["receipt_digest"] is True
    assert rp1.read_bytes() == b1 and rp2.read_bytes() == b2
    # show 返回 verified=false + files_check（不抛）；receipt 字节仍不变
    sh = _ok(_cli(root, "show", rec1["id"]))
    assert sh["verified"] is False and sh["checks"]["files"] is False and sh["receipt"] == rec1
    assert sh["files_check"]["mismatches"][0]["path"] == "report.md"
    assert rp1.read_bytes() == b1
    # 重发在文件被改时拒绝 008 零写
    e = _err(_redeliver(root, rec1["id"]), "NF-DLR-008")
    assert len(_receipts(root, "po_files-0001")) == 2 and rp1.read_bytes() == b1
    # --dir 指向未损坏副本仍可 verify（不改 receipt.source_root）
    clean_copy = tmp_path / "clean-copy"
    _files(clean_copy, {"report.md": original, "assets/chart.bin": bytes(range(24))})
    assert _ok(_cli(root, "verify", "--dir", str(clean_copy)))["verified"] is True
    sh_alt = _ok(_cli(root, "show", rec1["id"], "--dir", str(clean_copy)))
    assert sh_alt["verified"] is True
    # 恢复原文件 → verify 通过
    (out / "report.md").write_bytes(original)
    assert _ok(_cli(root, "verify"))["verified"] is True
    # 缺失：verify → 008，mismatch reason=missing；恢复后通过
    chart = (out / "assets" / "chart.bin").read_bytes()
    (out / "assets" / "chart.bin").unlink()
    e = _err(_cli(root, "verify", rec1["id"]), "NF-DLR-008")
    ms = e["result"]["receipts"][0]["files_check"]["mismatches"]
    assert len(ms) == 1 and ms[0]["path"] == "assets/chart.bin" and ms[0]["reason"] == "missing"
    assert _ok(_cli(root, "show", rec1["id"]))["verified"] is False
    _err(_redeliver(root, rec1["id"]), "NF-DLR-008")
    (out / "assets" / "chart.bin").write_bytes(chart)
    assert _ok(_cli(root, "verify"))["verified"] is True
    assert rp1.read_bytes() == b1 and rp2.read_bytes() == b2


# 12 order tamper: same-revision content change -> 009; lifecycle close legit -> verified + stale; historical snapshot tamper -> 009
def test_q12_order_tamper_lifecycle_and_snapshot(tmp_path: Path):
    root = tmp_path / "root"
    p = _make_released(root, "po_ord-0001", title="订单防篡改")
    out = _files(tmp_path / "deliverables", {"report.md": "订单绑定\n"})
    rec1 = _ok(_deliver(root, "po_ord-0001", directory=out, at=AT_DEL))["receipt"]
    assert _ok(_cli(root, "verify"))["verified"] is True
    good_bytes = p.read_bytes()
    good_doc = _read(p)
    # 同 revision 内容被直接改写（title，未走 lifecycle）
    tam = copy.deepcopy(good_doc)
    tam["title"] = "被篡改标题"
    _write_json(p, tam)
    e = _err(_cli(root, "verify"), "NF-DLR-009")
    rep = e["result"]
    assert rep["verified"] is False and rep["receipts"][0]["checks"]["order_binding"] is False
    assert rep["receipts"][0]["order_check"]["order_tampered"] is True
    assert any(i["code"] == "NF-DLR-009" and i.get("receipt_id") == rec1["id"] for i in rep["issues"])
    assert "$.title" in e["error"]["message"] or any("title" in i["message"] for i in rep["issues"])
    # show 只读报告 verified=false；status 仍可读出 stale + diff（把篡改摊在明面上）
    sh = _ok(_cli(root, "show", rec1["id"]))
    assert sh["verified"] is False and sh["order_check"]["order_tampered"] is True
    st = _ok(_cli(root, "status", "po_ord-0001"))
    assert st["state"] == "stale" and any(c["path"] == "$.title" and c["new"] == "被篡改标题" for c in st["changes"])
    rp = root / "delivery-receipts" / "po_ord-0001" / f"{rec1['id']}.json"
    rec_bytes = rp.read_bytes()
    assert _read(rp) == rec1  # 回执未被改写
    # 恢复订单 → verify 通过
    p.write_bytes(good_bytes)
    assert _ok(_cli(root, "verify"))["verified"] is True
    # 合法生命周期：released → closed（同 revision=1，digest 改变）；verify 仍通过并识别 lifecycle drift；stale diff state
    _ok_res(_ord(root, "close", "po_ord-0001", "--reason", "正式关闭", "--at", AT_CLOSE))
    closed_doc = _read(p)
    assert closed_doc["state"] == "closed" and closed_doc["revision"] == 1 and digest(closed_doc) != rec1["order_digest"]
    v = _ok(_cli(root, "verify", rec1["id"]))
    assert v["verified"] is True and v["receipts"][0]["checks"]["order_binding"] is True
    oc = v["receipts"][0]["order_check"]
    assert oc["order_drift_kind"] == "lifecycle" and oc["order_tampered"] is False and oc["order_matches_binding"] is False
    st2 = _ok(_cli(root, "status", "po_ord-0001"))
    assert st2["state"] == "stale" and st2["latest_receipt"]["id"] == rec1["id"]
    assert any(c["path"] == "$.state" and c["old"] == "released" and c["new"] == "closed" for c in st2["changes"])
    # closed 状态可再交付 → seq2 绑定 closed digest → up_to_date
    rec2 = _ok(_deliver(root, "po_ord-0001", directory=out, at=AT_DEL2, reason="关闭时归档交付"))["receipt"]
    assert rec2["seq"] == 2 and rec2["order_state_at_delivery"] == "closed" and rec2["order_digest"] == digest(closed_doc)
    assert _ok(_cli(root, "status", "po_ord-0001"))["state"] == "up_to_date" and _ok(_cli(root, "verify"))["verified"] is True
    # 历史 revision 快照被改：新订单 deliver rev1 → revise(写 r1 快照) → edit → release；篡改 r1 → verify 009
    root2 = tmp_path / "root2"
    p2 = _make_released(root2, "po_snap-0001", title="快照保护")
    out2 = _files(tmp_path / "deliverables2", {"report.md": "快照\n"})
    srec1 = _ok(_deliver(root2, "po_snap-0001", directory=out2, at=AT_DEL))["receipt"]
    assert _ok(_cli(root2, "verify"))["verified"] is True
    _ok_res(_ord(root2, "revise", "po_snap-0001", "--at", AT_REV))
    snap = root2 / "orders" / "revisions" / "po_snap-0001" / "r1.json"
    assert snap.is_file() and digest(_read(snap)) == srec1["order_digest"]
    patch = _write_json(tmp_path / "edit-snap.json", {"title": "快照保护 v2"})
    _ok_res(_ord(root2, "edit", "po_snap-0001", "--from", str(patch), "--at", AT_EDIT))
    _release(root2, "po_snap-0001", AT_REL2)
    assert _ok(_cli(root2, "verify", srec1["id"]))["verified"] is True
    snap_bytes = snap.read_bytes()
    sdoc = _read(snap)
    sdoc["title"] = "历史快照被篡改"
    _write_json(snap, sdoc)
    e = _err(_cli(root2, "verify", srec1["id"]), "NF-DLR-009")
    assert any("历史 revision 快照" in i["message"] or "r1.json" in i["message"] for i in e["result"]["issues"])
    snap.write_bytes(snap_bytes)
    assert _ok(_cli(root2, "verify", srec1["id"]))["verified"] is True
    assert _ok(_cli(root2, "verify", "po_snap-0001"))["verified"] is True


# 13 CLI human/JSON/stdin/inline manifest, alias delivery-status, empty root, bad refs
def test_q13_cli_human_stdin_inline_alias_and_ref_errors(tmp_path: Path):
    root = tmp_path / "root"
    _make_released(root, "po_cli-0001", title="CLI 测试")
    out = _files(tmp_path / "deliverables", {"report.md": "CLI 交付\n", "assets/a.txt": "extra"})
    # 空根 list 不建目录；verify 全部空列表通过
    fresh = tmp_path / "fresh-root"
    emp = _ok(_cli(fresh, "list"))
    assert emp["total"] == 0 and emp["invalid_count"] == 0 and emp["receipts"] == [] and emp["invalid"] == [] and len(emp["list_digest"]) == 64
    assert not fresh.exists()
    ver0 = _ok(_cli(fresh, "verify"))
    assert ver0["verified"] is True and ver0["total"] == 0 and ver0["receipts"] == []
    assert not fresh.exists()
    # human 输出 deliver（内联 manifest + --base-dir）
    inline = json.dumps([{"path": "report.md", "role": "primary"}], ensure_ascii=False)
    h = _cli(root, "deliver", "po_cli-0001", "--manifest", inline, "--base-dir", str(out), "--confirm",
             "--reason", "内联清单交付", "--by", "human:alice", "--name", "Alice", "--receiver", "客户B",
             "--at", AT_DEL, human=True)
    assert h.returncode == 0, h.stderr[:800]
    assert "已交付生产单 po_cli-0001" in h.stdout and "seq=1" in h.stdout and "order_written=False" in h.stdout
    assert "report.md" in h.stdout and "role=primary" in h.stdout and "order_digest=" in h.stdout and "delivered_by=Alice<human:alice>" in h.stdout
    lst = _ok(_cli(root, "list"))
    rec1 = lst["receipts"][0]
    assert rec1["receiver"] == "客户B" and rec1["files_count"] == 1
    # stdin manifest（--manifest - + --base-dir）再次交付 → seq2
    stdin_manifest = json.dumps({"files": [{"path": "report.md"}, {"path": "assets/a.txt", "role": "attachment"}]}).encode("utf-8")
    res = _cli(root, "deliver", "po_cli-0001", "--manifest", "-", "--base-dir", str(out), "--confirm",
               "--reason", "stdin 清单交付", "--by", "human:bob", "--name", "Bob", "--at", AT_DEL2, stdin=stdin_manifest)
    r2 = _ok(res)
    assert r2["seq"] == 2 and r2["redelivery_of"] is None and r2["files_count"] == 2
    rec2 = r2["receipt"]
    # human redeliver / show / list / status / verify
    hr = _cli(root, "redeliver", rec2["id"], "--confirm", "--reason", "human 重发", "--by", "human:carol",
              "--name", "Carol", "--at", AT_RD, human=True)
    assert hr.returncode == 0, hr.stderr[:800]
    assert "已重发交付回执" in hr.stdout and "redelivery_of=" + rec2["id"] in hr.stdout and "old_receipt_written=False" in hr.stdout
    rec3 = _ok(_cli(root, "list"))["receipts"][-1]
    assert rec3["seq"] == 3 and rec3["redelivery_of"] == rec2["id"]
    hs = _cli(root, "show", rec3["receipt_id"], human=True)
    assert hs.returncode == 0 and "verified=True" in hs.stdout and "redelivery_of=" + rec2["id"] in hs.stdout and "chain_length=3" in hs.stdout
    hl = _cli(root, "list", human=True)
    assert hl.returncode == 0 and rec1["receipt_id"] in hl.stdout and "total=3" in hl.stdout and "invalid=0" in hl.stdout
    hst = _cli(root, "status", "po_cli-0001", human=True)
    assert hst.returncode == 0 and "up_to_date" in hst.stdout and "latest_receipt=" + rec3["receipt_id"] in hst.stdout
    hv = _cli(root, "verify", human=True)
    assert hv.returncode == 0 and "verified=True" in hv.stdout and "total=3" in hv.stdout
    # 别名 delivery-status 与 delivery-receipt status JSON result 相同
    alias = _ok(run_cli("--json", "delivery-status", "--root", str(root), "po_cli-0001"))
    direct = _ok(_cli(root, "status", "po_cli-0001"))
    assert alias == direct and alias["state"] == "up_to_date"
    # 改标题（revise/edit）→ human status stale 显示 change 行
    _ok_res(_ord(root, "revise", "po_cli-0001", "--at", AT_REV))
    patch = _write_json(tmp_path / "edit-cli.json", {"title": "CLI 测试 第二稿"})
    _ok_res(_ord(root, "edit", "po_cli-0001", "--from", str(patch), "--at", AT_EDIT))
    hst2 = _cli(root, "status", "po_cli-0001", human=True)
    assert hst2.returncode == 0 and "stale" in hst2.stdout and "change $.title" in hst2.stdout and "CLI 测试 第二稿" in hst2.stdout
    # 引用/参数错误
    _err(_cli(root, "show", "badref"), "NF-DLR-011")
    _err(_cli(root, "show", "dr_0000000000000000"), "NF-DLR-002")
    _err(_cli(root, "status", "badref"), "NF-DLR-004")
    _err(_cli(root, "verify", "badref"), "NF-DLR-011")
    _err(_cli(root, "verify", "po_none-0001"), "NF-DLR-002")
    _err(_cli(root, "list", "--order", "badref"), "NF-DLR-011")
    _err(_deliver(root, "po_cli-0001", directory=out, rid="badid"), "NF-DLR-011")
    _err(_redeliver(root, "badref"), "NF-DLR-011")
    _err(_cli(root, "show", "po_nosuch-0001"), "NF-DLR-004")
    # 空列表 show po_（有订单无回执）：status 部分 not_delivered
    _make_released(root, "po_empty-0001")
    she = _ok(_cli(root, "show", "po_empty-0001"))
    assert she["total"] == 0 and she["receipts"] == [] and she["status"]["state"] == "not_delivered" and she["verified"] is True


# 14 perf + docs CLI §70 / plan §10 + existing CLI/schema regression
def test_q14_perf_docs_plan_and_regression(tmp_path: Path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    cli_text = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    head = "## 70. " + BT + "nf delivery-receipt" + BT
    assert head in cli_text
    sec = cli_text.split(head, 1)[1]
    for needle in ("nf-delivery-receipt/1", "nf-delivery-status/1", "delivery-receipt deliver", "delivery-receipt redeliver",
                   "delivery-receipt list", "delivery-receipt show", "delivery-receipt status", "delivery-receipt verify",
                   "delivery-receipts", "up_to_date", "stale", "not_delivered", "redelivery_of", "receipt_digest",
                   "NF-DLR-001", "NF-DLR-003", "NF-DLR-008", "NF-DLR-009", "V7-04", "order-branch", "未做/偏差"):
        assert needle in sec, needle
    plan_text = PLAN.read_text(encoding="utf-8")
    assert "## 10. 收口" in plan_text
    sec10 = plan_text.split("## 10. 收口", 1)[1]
    for needle in ("V7-08", "S1", "S5", "delivery_receipt.py", "test_v7_08_e2e.py", "14 passed", "未做"):
        assert needle in sec10, needle
    for cmd in ("order", "production-template", "production-series", "order-batch", "order-branch", "watch",
                "order-merge", "order-freeze", "delivery-receipt", "delivery-status"):
        h = run_cli(cmd, "--help")
        assert h.returncode == 0 and cmd in h.stdout, cmd
    reg = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    assert all("code" in c and "exit" in c for c in reg["codes"])
    assert len([c for c in reg["codes"] if c["code"].startswith("NF-DLR-")]) == 11
    assert not (SCHEMA_DIR / "nf-delivery-receipt.schema.json").exists()
    assert not (SCHEMA_DIR / "nf-delivery-status.schema.json").exists()
    # 性能：3 单 deliver + redeliver + 多轮 show/status/verify/list
    root = tmp_path / "root"
    oids = [f"po_perf-{i}" for i in range(3)]
    out = _files(tmp_path / "deliverables", {"report.md": "性能交付\n", "assets/a.bin": bytes(range(128))})
    for oid in oids:
        _make_released(root, oid, title=f"性能单 {oid}")
    t0 = time.perf_counter()
    recs = [_ok(_deliver(root, oid, directory=out, at=AT_DEL))["receipt"] for oid in oids]
    deliver_elapsed = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v7_08_e2e.deliver_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(deliver_elapsed) * 1000.0], environment=_perf_env))
    t1 = time.perf_counter()
    for i, rec in enumerate(recs):
        rr = _ok(_redeliver(root, rec["id"], at=AT_RD, by="human:bob", name="Bob"))
        assert rr["seq"] == 2 and rr["receipt"]["redelivery_of"] == rec["id"]
    redeliver_elapsed = time.perf_counter() - t1
    perf_results.append(perf_gate.check_samples("v7_08_e2e.redeliver_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(redeliver_elapsed) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    for _ in range(2):
        for rec in recs:
            sh = _ok(_cli(root, "show", rec["id"]))
            assert sh["verified"] is True
            st = _ok(_cli(root, "status", sh["order_id"]))
            assert st["state"] == "up_to_date" and st["latest_receipt"]["seq"] == 2
        v = _ok(_cli(root, "verify"))
        assert v["verified"] is True and v["total"] == 6 and v["valid_count"] == 6
        lst = _ok(_cli(root, "list"))
        assert lst["total"] == 6 and lst["invalid_count"] == 0
    query_elapsed = time.perf_counter() - t2
    perf_results.append(perf_gate.check_samples("v7_08_e2e.query_elapsed.max", budget_ms=30000.0, metric="max", samples_ms=[(query_elapsed) * 1000.0], environment=_perf_env))
    # 回归：既有未冻结订单生命周期照常；交付回执不阻塞写入；新稿旧回执仍验证
    p = _order_path(root, oids[0])
    _ok_res(_ord(root, "revise", oids[0], "--at", AT_REV))
    patch = _write_json(tmp_path / "perf-edit.json", {"title": "性能单改"})
    _ok_res(_ord(root, "edit", oids[0], "--from", str(patch), "--at", AT_EDIT))
    _release(root, oids[0], AT_REL2)
    assert _read(p)["title"] == "性能单改" and _read(p)["revision"] == 2
    new_rec = _ok(_deliver(root, oids[0], directory=out, at=AT_DEL2, reason="新稿性能交付"))["receipt"]
    assert new_rec["seq"] == 3 and new_rec["order_revision"] == 2
    assert _ok(_cli(root, "status", oids[0]))["state"] == "up_to_date"
    assert _ok(_cli(root, "verify", recs[0]["id"]))["verified"] is True
    assert _ok(_cli(root, "verify"))["verified"] is True and _ok(_cli(root, "verify"))["total"] == 7
    print(f"V7-08 perf: deliver_x3={deliver_elapsed:.2f}s redeliver_x3={redeliver_elapsed:.2f}s query_x2={query_elapsed:.2f}s")
    perf_gate.enforce(perf_results)
