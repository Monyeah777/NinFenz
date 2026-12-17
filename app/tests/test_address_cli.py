"""V6-07 对象地址：CLI address resolve / alias-add / index 与 order/revision/slot/run 深链。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import REPO, run_cli

AT = "2026-12-16T13:00:00+08:00"
D1 = "1" * 64


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return path


def _plan() -> dict:
    return {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                   "module": "mod-outline", "weight": 40, "inputs": ["SLT-01"],
                   "outputs": ["outline"], "inputs_digest": "a" * 64}],
        "modules": [{"id": "mod-outline", "version": "1.0.0"}],
        "assets": [], "slots": ["SLT-01"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3f" * 32,
    }


def _new(home: Path, tmp: Path, oid: str = "po_addr-0001", title: str = "地址测试单") -> None:
    patch = {"inputs": [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
             "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b" * 64},
             "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}]}
    pf = _write(tmp / "patch.json", patch)
    env = run_cli("order", "new", "--legacy", "--root", str(home), "--id", oid, "--title", title,
                  "--from", str(pf), "--at", AT, "--json").envelope()
    assert env["ok"], env


def _show(home: Path, oid: str = "po_addr-0001") -> dict:
    return run_cli("order", "show", oid, "--root", str(home), "--json").envelope()["result"]


def _addr(home: Path, uri: str) -> dict:
    env = run_cli("address", "resolve", uri, "--root", str(home), "--json").envelope()
    assert env["ok"] and env["exit"] == 0, env
    return env["result"]


def test_resolve_order_rename_keeps_address_and_digest_tracks_content(tmp_path: Path):
    home = tmp_path / "home"
    _new(home, tmp_path)
    before = _show(home)
    r1 = _addr(home, "nf://order/po_addr-0001")
    assert r1["schema"] == "nf-address-result/1"
    assert r1["state"] == "resolved"
    assert r1["object"]["kind"] == "order"
    assert r1["object"]["id"] == "po_addr-0001"
    assert r1["object"]["revision"] == 1
    assert r1["object"]["canonical_digest"] == before["canonical_digest"]
    # 大写 scheme/kind → 规范化到同一小写地址
    c = _addr(home, "NF://ORDER/po_addr-0001")
    assert c["state"] == "resolved"
    assert c["address"] == "nf://order/po_addr-0001"
    # 改名不改址（draft 可 edit）
    patch = _write(tmp_path / "title.json", {"title": "改过的新标题"})
    e = run_cli("order", "edit", "po_addr-0001", "--root", str(home), "--from", str(patch),
                "--at", AT, "--json").envelope()
    assert e["ok"], e
    after = _show(home)
    r2 = _addr(home, "nf://order/po_addr-0001")
    assert r2["state"] == "resolved"
    assert r2["object"]["id"] == "po_addr-0001"
    assert r2["object"]["title"] == "改过的新标题"
    assert r1["address"] == r2["address"], "改名后地址字符串不变"
    assert r2["object"]["canonical_digest"] == after["canonical_digest"]
    assert r2["object"]["canonical_digest"] != r1["object"]["canonical_digest"], "内容改 digest 变（地址不变）"
    # human 输出有 state
    human = run_cli("address", "resolve", "nf://order/po_addr-0001", "--root", str(home)).stdout
    assert "resolved" in human


def test_pinned_old_revision_is_always_openable_and_pin_never_falls_back(tmp_path: Path):
    home = tmp_path / "home"
    _new(home, tmp_path)
    rel = run_cli("order", "release", "po_addr-0001", "--root", str(home), "--at", AT, "--json").envelope()
    assert rel["ok"], rel
    rev1_digest = _show(home)["canonical_digest"]
    # revise → revision 2（旧 revision 快照留档）
    env = run_cli("order", "revise", "po_addr-0001", "--root", str(home), "--at", AT, "--json").envelope()
    assert env["ok"], env
    after = _show(home)
    assert after["order"]["revision"] == 2
    r1 = _addr(home, "nf://order/po_addr-0001@1")
    assert r1["state"] == "resolved"
    assert r1["object"]["revision"] == 1
    assert r1["object"]["canonical_digest"] == rev1_digest
    rh = _addr(home, "nf://order/po_addr-0001")
    assert rh["object"]["revision"] == 2
    assert rh["object"]["canonical_digest"] != rev1_digest
    # pin 不存在 → invalid，不回退到 head
    bad = _addr(home, "nf://order/po_addr-0001@9")
    assert bad["state"] == "invalid"
    assert bad["code"] == "NF-ADDR-003"
    assert bad["object"] is None
    # slot 子地址带 revision 范围
    s = _addr(home, "nf://order/po_addr-0001@1/slot/SLT-01")
    assert s["state"] == "resolved"
    assert s["object"]["kind"] == "slot"
    assert s["object"]["revision"] == 1
    sn = _addr(home, "nf://order/po_addr-0001@1/slot/NOPE")
    assert sn["state"] == "missing"
    # 特殊字符 slot
    patch = _write(tmp_path / "slot.json", {"inputs": [
        {"slot": "brief space", "uri": "b.md", "digest": D1, "kind": "file"},
        {"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}]})
    e = run_cli("order", "edit", "po_addr-0001", "--root", str(home), "--from", str(patch),
                "--at", AT, "--json").envelope()
    assert e["ok"], e
    sp = _addr(home, "nf://order/po_addr-0001@2/slot/brief%20space")
    assert sp["state"] == "resolved"
    assert sp["object"]["id"] == "brief space"


def test_runs_with_same_run_id_get_distinct_addresses(tmp_path: Path):
    home = tmp_path / "home"
    _new(home, tmp_path)
    rel = run_cli("order", "release", "po_addr-0001", "--root", str(home), "--at", AT, "--json").envelope()
    assert rel["ok"], rel
    pf = _write(tmp_path / "plan.json", _plan())
    for i in range(2):
        env = run_cli("order", "run", "po_addr-0001", "--root", str(home), "--plan", str(pf),
                      "--at", AT, "--json").envelope()
        assert env["ok"], env
    shown = _show(home)
    runs = shown["order"]["runs"]
    assert len(runs) == 2
    keys = [Path(r["run_dir"]).name for r in runs]
    assert len(set(keys)) == 2, keys
    a = _addr(home, f"nf://order/po_addr-0001@1/run/{keys[0]}")
    b = _addr(home, f"nf://order/po_addr-0001@1/run/{keys[1]}")
    assert a["state"] == "resolved" and b["state"] == "resolved"
    assert a["object"]["run_id"] == b["object"]["run_id"], "同 plan 的 run_id 可相同"
    assert a["object"]["id"] != b["object"]["id"], "不同 run_key 的地址对象不同"
    assert a["address"] != b["address"]
    nf = _addr(home, "nf://order/po_addr-0001@1/run/r9-99")
    assert nf["state"] == "missing"


def test_missing_invalid_forbidden_alias_and_error_envelope_address(tmp_path: Path):
    home = tmp_path / "home"
    _new(home, tmp_path)
    miss = _addr(home, "nf://order/po_nope-0001")
    assert miss["state"] == "missing"
    assert miss["code"] == "NF-ADDR-002"
    inv = _addr(home, "nf://order/..")
    assert inv["state"] == "invalid"
    assert inv["code"] == "NF-ADDR-001"
    # 错误信封带 address（V6-01 order 错误）
    e = run_cli("order", "show", "po_nope-0001", "--root", str(home), "--json").envelope()
    assert e["exit"] != 0
    assert e["error"].get("address") == "nf://order/po_nope-0001", e["error"]
    # forbidden store 标记
    extra = _write(home / "address-store.json", {"forbidden": ["nf://order/po_addr-0001"]})
    f = _addr(home, "nf://order/po_addr-0001")
    assert f["state"] == "forbidden"
    assert f["code"] == "NF-ADDR-005"
    assert f["object"] is None
    extra.unlink()
    # alias 登记 → moved + successor
    al = run_cli("address", "alias-add", "--root", str(home),
                 "--from", "nf://order/po_legacy", "--to", "nf://order/po_addr-0001",
                 "--reason", "renumbered", "--at", AT, "--by", "user", "--json").envelope()
    assert al["ok"], al
    mv = _addr(home, "nf://order/po_legacy")
    assert mv["state"] == "moved"
    assert mv["successor"] == "nf://order/po_addr-0001"
    assert mv["object"]["id"] == "po_addr-0001"
    # 覆盖已有 from → NF-ADDR-004
    dup = run_cli("address", "alias-add", "--root", str(home),
                  "--from", "nf://order/po_legacy", "--to", "nf://order/po_addr-0001",
                  "--at", AT, "--json").envelope()
    assert dup["exit"] == 1 and dup["error"]["code"] == "NF-ADDR-004"
    # alias 表文件是 append-only 记录
    from pathlib import Path as P
    table = json.loads((home / "address-aliases.json").read_text(encoding="utf-8"))
    assert len(table["aliases"]) == 1
    assert table["aliases"][0]["from"] == "nf://order/po_legacy"


def test_documents_modules_assets_and_index_from_address_store(tmp_path: Path):
    home = tmp_path / "home"
    _new(home, tmp_path)
    _write(home / "address-store.json", {
        "documents": [{"id": "doc_01", "title": "文档", "digest": "e" * 64,
                       "blocks": [{"id": "b_42", "digest": "f" * 64}]}],
        "modules": [{"id": "m1", "version": "1.0.0", "digest": "1" * 64},
                    {"id": "m1", "version": "1.2.0", "digest": "2" * 64}],
        "assets": [{"id": "asset-1", "digest": "3" * 64}],
    })
    d = _addr(home, "nf://document/doc_01")
    assert d["state"] == "resolved" and d["object"]["kind"] == "document"
    b = _addr(home, "nf://document/doc_01/block/b_42")
    assert b["state"] == "resolved" and b["object"]["kind"] == "block"
    m = _addr(home, "nf://module/m1@1.0.0")
    assert m["state"] == "resolved" and m["object"]["version"] == "1.0.0"
    a = _addr(home, "nf://asset/asset-1")
    assert a["state"] == "resolved" and a["object"]["canonical_digest"] == "3" * 64
    idx = run_cli("address", "index", "--root", str(home), "--json").envelope()
    assert idx["ok"], idx
    uris = idx["result"]["addresses"]
    assert "nf://order/po_addr-0001" in uris
    assert "nf://document/doc_01/block/b_42" in uris
    assert "nf://module/m1@1.2.0" in uris
    assert "nf://asset/asset-1" in uris
    assert idx["result"]["count"] == len(uris)
