"""V6-07 S5：14 道验收题的机检补充（编码/逃逸矩阵、错误信封 address+path、forbidden）。"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

from conftest import run_cli

AT = "2026-12-16T15:00:00+08:00"
D1 = "1" * 64


def _new(home: Path, tmp: Path, oid: str = "po_acc-addr-0001") -> None:
    patch = {"inputs": [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
             "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64},
             "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}]}
    pf = tmp / "patch.json"
    pf.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
    env = run_cli("order", "new", "--legacy", "--root", str(home), "--id", oid, "--title", "地址验收",
                  "--from", str(pf), "--at", AT, "--json").envelope()
    assert env["ok"], env


def _addr(home: Path, uri: str) -> dict:
    env = run_cli("address", "resolve", uri, "--root", str(home), "--json").envelope()
    assert env["ok"] and env["exit"] == 0, env
    return env["result"]


def test_q5_q8_q12_encoding_escape_matrix_and_canonical_variants(tmp_path: Path):
    home = tmp_path / "home"
    _new(home, tmp_path)
    bads = ["nf://order/..", "nf://order/%2e%2e", "nf://order/%2E%2E", "nf://order/C%3A",
            "nf://order/%2Fetc%2Fpasswd", "nf://order//po_acc-addr-0001", "nf://order/",
            "nf://order", "http://order/po_acc-addr-0001", "nf://order/po_acc-addr-0001?x=1",
            "nf://order/po_acc-addr-0001#frag", "nf://order/po_acc-addr-0001@x",
            "nf://order/po_acc-addr-0001@0", "nf://order/po_acc-addr-0001%ZZ",
            "nf://slot/SLT-01", "nf://order/" + "a" * 300]
    for b in bads:
        r = _addr(home, b)
        assert r["state"] == "invalid", b
        assert r["code"] == "NF-ADDR-001", (b, r["code"])
        assert r["message"] and r["fix"], b
    # canonical 变体等价
    a = _addr(home, "NF://ORDER/po_acc-addr-0001")
    assert a["state"] == "resolved" and a["address"] == "nf://order/po_acc-addr-0001"
    b = _addr(home, "nf://order/%70o_acc-addr-0001")  # %70 = p
    assert b["state"] == "resolved" and b["address"] == "nf://order/po_acc-addr-0001"
    # 特殊字符 document id（中文/空格/%/斜杠）round-trip
    doc_id = "文档 100%/a b"
    (home / "address-store.json").write_text(json.dumps({
        "documents": [{"id": doc_id, "digest": "e" * 64, "title": "特殊文档",
                       "blocks": [{"id": "b 1/2", "digest": "f" * 64}]}],
    }, ensure_ascii=False), encoding="utf-8")
    uri = "nf://document/" + quote(doc_id, safe="")
    r = _addr(home, uri)
    assert r["state"] == "resolved", r
    assert r["object"]["id"] == doc_id
    b2 = _addr(home, uri + "/block/" + quote("b 1/2", safe=""))
    assert b2["state"] == "resolved"
    assert b2["object"]["id"] == "b 1/2"


def test_q10_error_envelope_keeps_pointer_and_address(tmp_path: Path):
    home = tmp_path / "home"
    _new(home, tmp_path)
    e = run_cli("order", "show", "po_nope-0001", "--root", str(home), "--json").envelope()
    assert e["exit"] != 0
    err = e["error"]
    assert err.get("address") == "nf://order/po_nope-0001", err
    assert err.get("path"), "旧 pointer 必须保留"
    assert err.get("code") == "NF-ORD-006"
    # 解析 missing 的结果也有可读 code/message/fix（不是裸 404）
    r = _addr(home, "nf://order/po_nope-0001")
    assert r["state"] == "missing"
    assert r["code"] == "NF-ADDR-002"
    assert r["message"] and r["fix"]


def test_q9_forbidden_does_not_leak_object(tmp_path: Path):
    home = tmp_path / "home"
    _new(home, tmp_path)
    (home / "address-store.json").write_text(json.dumps(
        {"forbidden": ["nf://order/po_acc-addr-0001"]}), encoding="utf-8")
    r = _addr(home, "nf://order/po_acc-addr-0001")
    assert r["state"] == "forbidden"
    assert r["code"] == "NF-ADDR-005"
    assert r["object"] is None, "forbidden 不泄露对象"
    assert "凭据" in r["message"] or "capability" in r["message"]
