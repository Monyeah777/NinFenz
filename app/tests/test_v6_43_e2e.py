"""V6-43 产物 diff / 两次装配对照 S1–S5 e2e（真 core + CLI + schema/fixtures + 三面 + Studio 静态；MCP 见 desktop 测试）。

覆盖 14 道：schema/fixtures/registry/docs；同 run/同内容 identical；changed 文本 Myers 行级 +/-；added 块；removed 块；
card/qa/preview 按 id 对齐；回源（run_fragment/output_file/point_unit → fresh/stale/missing）；summary 复算一致；
无 diff→identical 与边界/坏输入；显式 accept（缺 side/缺 confirm→拒，幂等，换侧新记录，stale/被改拒，旧报告保留，比较/保存不改指针）；
tamper/stale/verify/list；CLI/MCP/Studio 静态/consent/零写；10k 块与 10k 行性能 + 病态 D 退化 exact=false；回归旧语义。
运行：python -X utf8 -m pytest app/tests/test_v6_43_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

SCHEMA_DIR = REPO / "app" / "schema"
FIX = REPO / "app" / "fixtures" / "assembly-diff"
ROOT_FIX = FIX / "root"
FIX_SCHEMAS = [
    "nf-assembly-diff", "nf-assembly-diff-verify", "nf-assembly-diff-save", "nf-assembly-diff-list",
    "nf-assembly-diff-source", "nf-diff-accept", "nf-diff-acceptance-list",
]
AT = "2026-12-18T01:00:00+08:00"
AT2 = "2026-12-18T02:00:00+08:00"


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / (name + ".schema.json")).read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], "%s 不合 schema: %s" % (name, [e.message for e in errs])


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _write_bytes(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _cli_env(*args: str):
    return run_cli("--json", *args).envelope()


def _cli_ok(*args: str):
    env = _cli_env(*args)
    assert env["exit"] == 0 and env["ok"] is True, env
    return env["result"]


def _cli_err(*args: str):
    env = _cli_env(*args)
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), env
    err = env["error"]
    assert err.get("code") and err.get("message") and err.get("fix"), err
    return env


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0 and env["ok"] is True, (op, env.get("error"))
    return env["result"]


def _fail(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False and env.get("error"), (op, env)
    if code is not None:
        assert env["error"]["code"] == code, (op, code, env["error"])
    return env


def _copy_fixture(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    shutil.copytree(ROOT_FIX, root)
    return root


def _fresh_root(tmp_path: Path) -> Path:
    root = _copy_fixture(tmp_path)
    shutil.rmtree(root / "assembly-diffs", ignore_errors=True)
    shutil.rmtree(root / "delivery-acceptances", ignore_errors=True)
    return root


def _build(core: Path, root: Path, frm: dict, to: dict, **kw) -> dict:
    req = {"root": str(root), "from": frm, "to": to}
    req.update(kw)
    return _ok(core, "diff-build", req)


def _report_digest(rep: dict) -> str:
    body = {k: v for k, v in rep.items() if k not in ("report_digest", "id", "created_at", "metrics")}
    return _digest(body)


def _split_lines(text: str) -> list[str]:
    if text == "":
        return []
    parts = text.split("\n")
    if text.endswith("\n"):
        parts.pop()
    return [p[:-1] if p.endswith("\r") else p for p in parts]


def _verify_line_diff(ld: dict, before_text: str, after_text: str) -> None:
    """用 hunks 逐行还原 before/after：a/b 起点/计数、上下文、+/- 文本、stats 全部对得上（Myers 结果可重放）。"""
    a = _split_lines(before_text)
    b = _split_lines(after_text)
    assert ld["algorithm"] == "myers" and isinstance(ld["exact"], bool), ld
    a_pos = 0
    b_pos = 0
    added = removed = equal = 0
    for h in ld["hunks"]:
        a_start_idx = h["a_start"] - 1 if h["a_count"] > 0 else h["a_start"]
        b_start_idx = h["b_start"] - 1 if h["b_count"] > 0 else h["b_start"]
        assert a_start_idx >= a_pos and b_start_idx >= b_pos, (h, a_pos, b_pos)
        gap = a_start_idx - a_pos
        assert gap == b_start_idx - b_pos, "hunks 之间未包含的等行必须两侧同步推进"
        for k in range(gap):
            assert a[a_pos + k] == b[b_pos + k]
        equal += gap
        a_pos += gap
        b_pos += gap
        na = nb = 0
        for ln in h["lines"]:
            op, text = ln["op"], ln["text"]
            if op == " ":
                assert a[a_pos] == text and b[b_pos] == text
                a_pos += 1
                b_pos += 1
                equal += 1
            elif op == "-":
                assert a[a_pos] == text
                a_pos += 1
                removed += 1
            elif op == "+":
                assert b[b_pos] == text
                b_pos += 1
                added += 1
            else:
                raise AssertionError("未知 op: %r" % op)
            if op != "+":
                na += 1
            if op != "-":
                nb += 1
        assert na == h["a_count"] and nb == h["b_count"], (h, na, nb)
    rest = len(a) - a_pos
    assert rest == len(b) - b_pos, "尾部等行两侧长度须一致"
    for k in range(rest):
        assert a[a_pos + k] == b[b_pos + k]
    equal += rest
    assert ld["stats"] == {"added": added, "removed": removed, "equal": equal}, (ld["stats"], added, removed, equal)


def _assert_summary(rep: dict) -> None:
    """summary/ids/digests/line_diff 全部复算（不只信记录值）。"""
    changes = rep["changes"]
    changed = sum(1 for c in changes if c["state"] == "changed")
    added = sum(1 for c in changes if c["state"] == "added")
    removed = sum(1 for c in changes if c["state"] == "removed")
    kinds = {"section": 0, "block": 0, "card": 0, "qa": 0, "assembly": 0}
    la = lr = le = 0
    for c in changes:
        kinds[c["kind"]] += 1
        assert (c["before"] is not None) + (c["after"] is not None) == (2 if c["state"] == "changed" else 1)
        for side in ("before", "after"):
            u = c[side]
            if u is None:
                continue
            assert u["digest"] == _digest({"text": u["text"], "kind": u["kind"], "fields": u["fields"]}), side
            _js("nf-assembly-diff", rep) if False else None
        bd = c["before"]["digest"] if c["before"] else None
        ad = c["after"]["digest"] if c["after"] else None
        assert c["id"] == "chg_" + _digest({"kind": c["kind"], "path": c["path"], "state": c["state"], "before": bd, "after": ad})[:16]
        ld = c["line_diff"]
        _verify_line_diff(ld, (c["before"] or {}).get("text", ""), (c["after"] or {}).get("text", ""))
        la += ld["stats"]["added"]
        lr += ld["stats"]["removed"]
        le += ld["stats"]["equal"]
    sm = rep["summary"]
    assert sm["changed"] == changed and sm["added"] == added and sm["removed"] == removed
    assert sm["total_changes"] == len(changes)
    assert sm["changed_kinds"] == kinds
    assert sm["line_stats"] == {"added": la, "removed": lr, "equal": le}
    assert sm["first_change"] == (changes[0]["path"] if changes else None)
    assert sm["units_from"] == rep["inputs"]["from"]["units"] and sm["units_to"] == rep["inputs"]["to"]["units"]
    assert sm["identical"] == (len(changes) == 0 and rep["inputs"]["from"]["digest"] == rep["inputs"]["to"]["digest"])
    assert rep["id"] == "ad_" + rep["report_digest"][:16]
    assert rep["report_digest"] == _report_digest(rep)
    _js("nf-assembly-diff", rep)


# ============================================================ Q1 schema / fixtures / registry / docs

def test_q1_schema_fixtures_registry_docs(core):
    for schema in FIX_SCHEMAS:
        valids = list((REPO / "app/fixtures/schema/valid" / schema).glob("*.json"))
        invalids = list((REPO / "app/fixtures/schema/invalid" / schema).glob("*.json"))
        assert valids and len(invalids) >= 2, schema
        for p in valids:
            _js(schema, _load(p))
        for p in invalids:
            assert list(jsonschema.Draft202012Validator(_schema(schema)).iter_errors(_load(p))), p
    rep = _load(REPO / "app/fixtures/schema/valid/nf-assembly-diff/minimal.json")
    _assert_summary(rep)
    assert rep["summary"]["changed"] == 1 and rep["summary"]["added"] == 1 and rep["summary"]["removed"] == 1
    assert rep["summary"]["identical"] is False
    assert rep["align"]["strategy"] == "section_block" and rep["align"]["key"] == "section_heading+block_lcs"
    assert rep["inputs"]["from"]["kind"] == "run" and rep["inputs"]["from"]["form"] == "longform"
    assert rep["inputs"]["from"]["source"]["provenance"] == "runs/po_demo/r1/provenance.json"
    ver = _load(REPO / "app/fixtures/schema/valid/nf-assembly-diff-verify/minimal.json")
    assert ver["schema"] == "nf-assembly-diff-verify/1" and ver["valid"] is True
    assert ver["current"] is True and ver["stale"] is False
    assert ver["verify_digest"] == _digest({k: v for k, v in ver.items() if k != "verify_digest"})
    sv = _load(REPO / "app/fixtures/schema/valid/nf-assembly-diff-save/minimal.json")
    assert sv["schema"] == "nf-assembly-diff-save/1" and sv["saved"] is True and sv["already"] is False and sv["confirm"] is True
    assert sv["report_digest"] == rep["report_digest"] and sv["report_id"] == rep["id"]
    al = _load(REPO / "app/fixtures/schema/valid/nf-diff-acceptance-list/minimal.json")
    assert al["count"] == 1 and al["current"]["valid"] is True and al["current"]["pointer"]["side"] == "to"
    acc = _load(REPO / "app/fixtures/schema/valid/nf-diff-accept/minimal.json")
    assert acc["schema"] == "nf-diff-accept/1" and acc["side"] == "to" and acc["accepted_by"] == "tester"
    assert acc["id"] == "ac_" + _digest({"report_digest": acc["report_digest"], "side": acc["side"]})[:16]
    assert acc["accept_digest"] == _digest({k: v for k, v in acc.items() if k != "accept_digest"})
    assert acc["chosen"]["kind"] == "run" and acc["chosen"]["ref"] == "runs/po_demo/r2"
    sdoc = _load(REPO / "app/fixtures/schema/valid/nf-assembly-diff-source/minimal.json")
    assert sdoc["summary"]["missing"] == 0 and sdoc["summary"]["stale"] == 0 and sdoc["summary"]["fresh"] >= 2
    assert sdoc["source_digest"] == _digest({k: v for k, v in sdoc.items() if k != "source_digest"})

    # fixture root: 3 saved reports, 1 acceptance + current pointer, list valid
    lst = _ok(core, "diff-list", {"root": str(ROOT_FIX)})
    assert lst["schema"] == "nf-assembly-diff-list/1" and lst["count"] == 3 and lst["invalid"] == []
    assert all(r["valid"] for r in lst["reports"])
    forms = sorted(r["from"]["form"] for r in lst["reports"])
    assert forms == ["cards", "longform", "qa"], forms
    allst = _ok(core, "diff-acceptance-list", {"root": str(ROOT_FIX)})
    assert allst["count"] == 1 and allst["current"]["valid"] is True and allst["current"]["pointer"]["side"] == "to"
    assert _ok(core, "diff-show", {"root": str(ROOT_FIX), "id": rep["id"]})["report_digest"] == rep["report_digest"]

    # registry / MCP / nf-tools / capabilities
    reg = json.loads((REPO / "app/capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    reads = ["diff-build", "diff-show", "diff-verify", "diff-list", "diff-source",
             "diff-acceptance-list", "diff-acceptance-show"]
    writes = ["diff-save", "diff-accept"]
    for n in reads:
        e = by[n]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False, n
        assert e["annotations"]["readOnlyHint"] is True and e["annotations"]["idempotentHint"] is True, n
        assert e["input_schema"].get("additionalProperties") is False, n
    for n in writes:
        e = by[n]
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit" and e["consent_required"] is True, n
        assert e["annotations"]["readOnlyHint"] is False and e["annotations"]["destructiveHint"] is False, n
        assert e["examples"] and any("output" in x for x in e["examples"]) and not e["examples"][0]["name"].endswith("-input-shape"), n
    assert by["diff-save"]["examples"][0]["name"] == "diff-save-real"
    assert by["diff-accept"]["examples"][0]["name"] == "diff-accept-real"
    assert "anyOf" in by["diff-show"]["input_schema"] and "anyOf" in by["diff-verify"]["input_schema"]
    assert "side" in by["diff-accept"]["input_schema"]["properties"] and set(by["diff-accept"]["input_schema"]["required"]) == {"root", "id", "side", "confirm"}
    caps = json.loads((REPO / "protocol/capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert caps["diff-save"] == "edit" and caps["diff-accept"] == "edit"
    assert all(n not in caps for n in reads)
    tools_doc = json.loads((REPO / "app/nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools_doc["ops"]}
    for n in reads:
        assert ops[n]["side_effect"] == "none" and ops[n]["documented"] is True, n
    for n in writes:
        assert ops[n]["side_effect"] == "fs_write" and ops[n]["documented"] is True, n
    mcp = json.loads((REPO / "app/mcp-capability-tools.json").read_text(encoding="utf-8"))
    mt = {t["name"]: t for t in mcp["tools"]}
    for n in reads + writes:
        assert n in mt and mt[n]["annotations"] == by[n]["annotations"], n

    # docs
    cli = (REPO / "app/docs/CLI.md").read_text(encoding="utf-8")
    assert "## 39. `nf diff` 子命令（V6-43 产物 diff / 两次装配对照" in cli
    for op in reads + writes:
        assert ("`" + op + "`") in cli, op
    for needle in ("NF-AD-001", "NF-AD-011", "NF-AD-013", "NF-AD-016", "section_heading+block_lcs", "block_id",
                   "card_id", "qa_id", "myers", "exact=false", "delivery-acceptances", "nf-diff-accept/1",
                   "WinUI 构建 / UI smoke / 屏幕阅读器实测未跑"):
        assert needle in cli, needle
    contract = (REPO / "app/docs/CONTRACT.md").read_text(encoding="utf-8")
    assert "## 5.53 V6-43 产物 diff" in contract
    for needle in ("nf-assembly-diff/1", "nf-diff-accept/1", "report_digest", "section_block", "card_id", "qa_id",
                   "delivery-acceptances", "NF-AD-013", "explicitly" if False else "显式接受"):
        assert needle in contract, needle
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py"):
        p = subprocess.run([sys.executable, script, "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, (script, p.stdout[-1200:], p.stderr[-1200:])
    codes = {r["code"] for r in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in range(1, 17):
        assert ("NF-AD-%03d" % i) in codes, i


# ============================================================ Q2 identical two same runs

def test_q2_two_same_runs_identical(tmp_path, core):
    root = _copy_fixture(tmp_path)
    rep = _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "run", "ref": "runs/po_demo/r1"}, at=AT)
    _assert_summary(rep)
    assert rep["summary"]["identical"] is True and rep["changes"] == []
    assert rep["summary"]["changed"] == 0 and rep["summary"]["added"] == 0 and rep["summary"]["removed"] == 0
    assert rep["summary"]["total_changes"] == 0 and rep["summary"]["first_change"] is None
    assert rep["inputs"]["from"]["digest"] == rep["inputs"]["to"]["digest"] == _sha((root / "runs/po_demo/r1/result.md").read_bytes())
    assert rep["inputs"]["from"]["form"] == "longform" and rep["inputs"]["from"]["kind"] == "run"
    assert rep["inputs"]["from"]["units"] == 6 and rep["inputs"]["to"]["units"] == 6
    assert rep["align"]["strategy"] == "section_block" and rep["align"]["unit_kind"] == "block"

    # r1 → r2 twice with different at: same report_digest/id/changes（同输入同 digest）
    a = _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "run", "ref": "runs/po_demo/r2"}, at=AT)
    b = _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "run", "ref": "runs/po_demo/r2"}, at=AT2)
    assert a["report_digest"] == b["report_digest"] and a["id"] == b["id"] and a["changes"] == b["changes"]
    assert a["created_at"] != b["created_at"] and a["metrics"]["elapsed_ms"] >= 0
    saved = _load(FIX / "run_report.json")
    assert saved["report_digest"] == a["report_digest"] and saved["id"] == a["id"]
    _assert_summary(a)

    # same content via output files / cross kind run vs output → identical
    c = _build(core, root, {"kind": "output", "ref": "out/from.md"}, {"kind": "output", "ref": "out/same.md"})
    assert c["summary"]["identical"] is True and c["changes"] == [] and c["id"] != a["id"]
    d = _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "output", "ref": "out/from.md"})
    assert d["inputs"]["from"]["digest"] == d["inputs"]["to"]["digest"]
    assert d["summary"]["identical"] is True and d["changes"] == []
    assert d["inputs"]["from"]["kind"] == "run" and d["inputs"]["to"]["kind"] == "output"
    for r in (rep, c, d):
        _assert_summary(r)
    # verify by object + by saved id (fixture root)
    v = _ok(core, "diff-verify", {"root": str(root), "report": a})
    assert v["valid"] is True and v["current"] is True and v["stale"] is False and v["issues"] == []
    assert v["report_digest"] == a["report_digest"] and v["recomputed_digest"] == a["report_digest"] and v["computed_id"] == a["id"]
    assert v["verify_digest"] == _digest({k: x for k, x in v.items() if k != "verify_digest"})
    v2 = _ok(core, "diff-verify", {"root": str(ROOT_FIX), "id": saved["id"]})
    assert v2["valid"] is True and v2["current"] is True
    _js("nf-assembly-diff-verify", v)


# ============================================================ Q3 changed text: Myers line diff

def test_q3_changed_text_myers_line_diff(tmp_path, core):
    root = _copy_fixture(tmp_path)
    rep = _build(core, root, {"kind": "output", "ref": "out/from.md"}, {"kind": "output", "ref": "out/to.md"}, at=AT)
    _assert_summary(rep)
    ch = [c for c in rep["changes"] if c["state"] == "changed"]
    assert len(ch) == 1
    c = ch[0]
    assert c["kind"] == "block" and c["before"]["text"] == "第一段原有文本。" and c["after"]["text"] == "第一段改过的文本。"
    assert c["before"]["digest"] != c["after"]["digest"]
    ld = c["line_diff"]
    assert ld["algorithm"] == "myers" and ld["exact"] is True and ld["context"] == 3
    assert ld["stats"] == {"added": 1, "removed": 1, "equal": 0}
    hunks = ld["hunks"]
    assert len(hunks) == 1 and hunks[0]["a_start"] == 1 and hunks[0]["a_count"] == 1 and hunks[0]["b_start"] == 1 and hunks[0]["b_count"] == 1
    ops = [(x["op"], x["text"]) for x in hunks[0]["lines"]]
    assert ops == [("-", "第一段原有文本。"), ("+", "第一段改过的文本。")], ops
    _verify_line_diff(ld, c["before"]["text"], c["after"]["text"])
    # 每条 change 的行级 diff 都可还原
    for cc in rep["changes"]:
        _verify_line_diff(cc["line_diff"], (cc["before"] or {}).get("text", ""), (cc["after"] or {}).get("text", ""))

    # 单块 12 行，中间一行改：context=3 vs context=0 的 hunk 起点/上下文
    lines_a = ["line %d" % i for i in range(1, 13)]
    lines_b = list(lines_a)
    lines_b[5] = "line 6 changed"
    a_text = "\n".join(lines_a) + "\n"
    b_text = "\n".join(lines_b) + "\n"
    (root / "out/long_from.md").write_bytes(a_text.encode("utf-8"))
    (root / "out/long_to.md").write_bytes(b_text.encode("utf-8"))
    r3 = _build(core, root, {"kind": "output", "ref": "out/long_from.md"}, {"kind": "output", "ref": "out/long_to.md"}, context=3, at=AT)
    _assert_summary(r3)
    c3 = r3["changes"][0]
    h3 = c3["line_diff"]["hunks"]
    assert len(h3) == 1, h3
    assert (h3[0]["a_start"], h3[0]["a_count"], h3[0]["b_start"], h3[0]["b_count"]) == (3, 7, 3, 7), h3[0]
    assert [x["op"] for x in h3[0]["lines"]] == [" ", " ", " ", "-", "+", " ", " ", " "]
    assert h3[0]["lines"][3]["text"] == "line 6" and h3[0]["lines"][4]["text"] == "line 6 changed"
    _verify_line_diff(c3["line_diff"], a_text, b_text)
    r0 = _build(core, root, {"kind": "output", "ref": "out/long_from.md"}, {"kind": "output", "ref": "out/long_to.md"}, context=0, at=AT)
    _assert_summary(r0)
    h0 = r0["changes"][0]["line_diff"]["hunks"]
    assert len(h0) == 1 and (h0[0]["a_start"], h0[0]["a_count"], h0[0]["b_start"], h0[0]["b_count"]) == (6, 1, 6, 1), h0[0]
    assert [x["op"] for x in h0[0]["lines"]] == ["-", "+"]
    assert r0["changes"][0]["line_diff"]["context"] == 0 and r3["changes"][0]["line_diff"]["context"] == 3
    # context 进 report_digest（不同 context → 不同 digest）
    assert r3["report_digest"] != r0["report_digest"]


# ============================================================ Q4 added block / Q5 removed block

def test_q4_added_block_and_section(tmp_path, core):
    root = _copy_fixture(tmp_path)
    rep = _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "run", "ref": "runs/po_demo/r2"}, at=AT)
    added = [c for c in rep["changes"] if c["state"] == "added"]
    assert len(added) == 1
    c = added[0]
    assert c["kind"] == "block" and c["before"] is None
    assert c["after"]["text"] == "新增段落。"
    assert c["path"].startswith("sections/h_") and c["path"].endswith("/blocks/1"), c["path"]
    assert c["after"]["source_refs"] and c["after"]["source_refs"][-1]["kind"] == "run_output"
    ld = c["line_diff"]
    assert ld["stats"] == {"added": 1, "removed": 0, "equal": 0}
    assert [[x["op"] for x in h["lines"]] for h in ld["hunks"]] == [["+"]]
    assert ld["hunks"][0]["a_count"] == 0 and ld["hunks"][0]["b_count"] == 1
    assert rep["summary"]["added"] == 1
    _assert_summary(rep)
    # 整段新 section：section added + block added
    a = "## 甲\n\n甲段。\n"
    b = "## 甲\n\n甲段。\n\n## 乙\n\n乙段。\n"
    (root / "out/sec_from.md").write_bytes(a.encode("utf-8"))
    (root / "out/sec_to.md").write_bytes(b.encode("utf-8"))
    r2 = _build(core, root, {"kind": "output", "ref": "out/sec_from.md"}, {"kind": "output", "ref": "out/sec_to.md"}, at=AT)
    _assert_summary(r2)
    kinds = [(c["kind"], c["state"]) for c in r2["changes"]]
    assert ("section", "added") in kinds and ("block", "added") in kinds, kinds
    assert r2["summary"]["changed"] == 0 and r2["summary"]["removed"] == 0 and r2["summary"]["added"] == 2
    assert all(c["before"] is None for c in r2["changes"])
    # empty → non-empty: 全部 added
    r3 = _build(core, root, {"kind": "output", "ref": "out/empty.md"}, {"kind": "output", "ref": "out/from.md"}, at=AT)
    _assert_summary(r3)
    assert r3["summary"]["added"] == r3["summary"]["total_changes"] > 0 and r3["summary"]["changed"] == 0 and r3["summary"]["removed"] == 0


def test_q5_removed_block(tmp_path, core):
    root = _copy_fixture(tmp_path)
    rep = _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "run", "ref": "runs/po_demo/r2"}, at=AT)
    removed = [c for c in rep["changes"] if c["state"] == "removed"]
    assert len(removed) == 1
    c = removed[0]
    assert c["kind"] == "block" and c["after"] is None
    assert c["before"]["text"] == "将被删除的段落。"
    assert c["path"].startswith("sections/h_") and c["path"].endswith("/blocks/2"), c["path"]
    assert c["before"]["source_refs"] and c["before"]["source_refs"][-1]["kind"] == "run_output"
    ld = c["line_diff"]
    assert ld["stats"] == {"added": 0, "removed": 1, "equal": 0}
    assert [[x["op"] for x in h["lines"]] for h in ld["hunks"]] == [["-"]]
    assert ld["hunks"][0]["a_count"] == 1 and ld["hunks"][0]["b_count"] == 0
    assert rep["summary"]["removed"] == 1
    _assert_summary(rep)
    # 全删：非空 → 空
    r2 = _build(core, root, {"kind": "output", "ref": "out/from.md"}, {"kind": "output", "ref": "out/empty.md"}, at=AT)
    _assert_summary(r2)
    assert r2["summary"]["removed"] == r2["summary"]["total_changes"] > 0
    assert r2["summary"]["added"] == 0 and r2["summary"]["changed"] == 0
    assert all(c["state"] == "removed" and c["after"] is None for c in r2["changes"])
    assert r2["inputs"]["to"]["units"] == 0 and r2["summary"]["units_to"] == 0



# ============================================================ Q6 card / qa / preview / graph aligned

def test_q6_card_qa_and_preview_aligned(tmp_path, core):
    root = _copy_fixture(tmp_path)
    deck = _build(core, root, {"kind": "assembly", "ref": "card-decks/deck_76fc3de0f543e77e.json"},
                   {"kind": "assembly", "ref": "out/deck_to.json"}, at=AT)
    _assert_summary(deck)
    assert deck["align"]["strategy"] == "card_id" and deck["align"]["key"] == "card_id" and deck["align"]["unit_kind"] == "card"
    assert deck["inputs"]["from"]["form"] == "cards" and deck["inputs"]["from"]["units"] == 3
    assert deck["summary"]["changed"] == 1 and deck["summary"]["added"] == 1 and deck["summary"]["removed"] == 1
    ch = {c["state"]: c for c in deck["changes"]}
    assert set(ch) == {"changed", "added", "removed"}
    cc = ch["changed"]
    assert cc["kind"] == "card" and cc["path"] == "cards/card_pt_dc77eba034f5a793"
    assert cc["before"]["key"] == cc["after"]["key"] == "card_pt_dc77eba034f5a793"
    assert cc["before"]["fields"]["title"] == "成本结论" == cc["after"]["fields"]["title"]
    assert cc["before"]["text"].startswith("成本结论\n") and "32%" in cc["before"]["text"] and "45%" in cc["after"]["text"]
    assert cc["before"]["digest"] != cc["after"]["digest"]
    ops = [ln for h in cc["line_diff"]["hunks"] for ln in h["lines"]]
    assert any(ln["op"] == "-" and "32%" in ln["text"] for ln in ops)
    assert any(ln["op"] == "+" and "45%" in ln["text"] for ln in ops)
    assert cc["before"]["source_refs"] and cc["before"]["source_refs"][0]["kind"] == "point_unit"
    ad = ch["added"]
    assert ad["before"] is None and ad["kind"] == "card" and ad["path"] == "cards/card_0123456789abcdef"
    assert ad["after"]["text"].startswith("新增提示\n")
    rm = ch["removed"]
    assert rm["after"] is None and rm["kind"] == "card" and rm["path"] == "cards/card_sources"
    assert rm["before"]["text"].startswith("来源脚注")

    # qa-set：按 qa id 对齐；答案变化 + status candidate→confirmed；新增
    qa = _build(core, root, {"kind": "assembly", "ref": "qa-sets/qaset_0995052ab5ffdb23.json"},
                {"kind": "assembly", "ref": "out/qaset_to.json"}, at=AT)
    _assert_summary(qa)
    assert qa["align"]["strategy"] == "qa_id" and qa["align"]["key"] == "qa_id" and qa["inputs"]["from"]["form"] == "qa"
    assert qa["summary"]["changed"] == 1 and qa["summary"]["added"] == 1 and qa["summary"]["removed"] == 0
    qc = next(c for c in qa["changes"] if c["state"] == "changed")
    assert qc["kind"] == "qa" and qc["path"] == "qa/qa_ff5252d8f15d30bf"
    assert qc["before"]["fields"]["status"] == "candidate" and qc["after"]["fields"]["status"] == "confirmed"
    assert "32%" in qc["before"]["text"] and "45%" in qc["after"]["text"]
    qlines = [ln for h in qc["line_diff"]["hunks"] for ln in h["lines"]]
    assert {"op": "-", "text": "A: 采用批处理后，单件处理成本下降 32%。"} in qlines
    assert {"op": "+", "text": "A: 采用批处理后，单件处理成本下降 45%。"} in qlines
    qad = next(c for c in qa["changes"] if c["state"] == "added")
    assert qad["path"] == "qa/qa_0123456789abcdef" and qad["after"]["fields"]["question"] == "新增问题？"

    # preview（V6-37）：cards preview → preview 与 deck 的按 card id 差异一致；qa preview 与 qa-set 差异一致
    pv = _build(core, root, {"kind": "assembly", "ref": "previews/cards_from_preview.json"},
                {"kind": "assembly", "ref": "previews/cards_to_preview.json"}, at=AT)
    _assert_summary(pv)
    assert pv["inputs"]["from"]["form"] == "cards" and pv["align"]["strategy"] == "card_id"
    assert pv["changes"] == deck["changes"], "把 deck 换成等价的 preview 不应改变按 card id 对齐的差异"
    qpv = _build(core, root, {"kind": "assembly", "ref": "previews/qa_from_preview.json"},
                 {"kind": "assembly", "ref": "previews/qa_to_preview.json"}, at=AT)
    _assert_summary(qpv)
    assert qpv["changes"] == qa["changes"]
    # deck_to 与等价 preview_to：单元全部对齐（0 语义 changes）但整文档 digest 不同 → 不冒充 identical，显式 assembly changed
    cross = _build(core, root, {"kind": "assembly", "ref": "out/deck_to.json"},
                   {"kind": "assembly", "ref": "previews/cards_to_preview.json"}, at=AT)
    _assert_summary(cross)
    assert cross["summary"]["identical"] is False and cross["summary"]["changed_kinds"]["assembly"] == 1
    assert [(c["kind"], c["state"], c["path"]) for c in cross["changes"]] == [("assembly", "changed", "$")]

    # projection graph（V6-30）→ longform block_id 对齐；相同 → identical；改一个 placement → changed block + source_refs
    g = _build(core, root, {"kind": "assembly", "ref": "projections/proj_4b92ffbab46fb593.json"},
               {"kind": "assembly", "ref": "projections/proj_4b92ffbab46fb593.json"}, at=AT)
    assert g["summary"]["identical"] is True and g["changes"] == []
    assert g["align"]["strategy"] == "section_block" and g["align"]["key"] == "block_id" and g["inputs"]["from"]["form"] == "longform"
    assert g["inputs"]["from"]["units"] >= 4
    gd = _load(root / "projections/proj_4b92ffbab46fb593.json")
    gd2 = copy.deepcopy(gd)
    hit = None
    for pnode in gd2["placements"]:
        if pnode.get("form") == "longform" and pnode.get("unit_id") == "body":
            pnode["rendered"] = pnode["rendered"] + "（改）"
            hit = pnode["id"]
            break
    assert hit
    gd2.pop("projection_digest", None)
    tmpg = {k: v for k, v in gd2.items() if k not in ("projection_digest", "created_at", "updated_at", "by")}
    gd2["projection_digest"] = _digest(tmpg)
    _write(root / "out/graph_to.json", gd2)
    gdiff = _build(core, root, {"kind": "assembly", "ref": "projections/proj_4b92ffbab46fb593.json"},
                   {"kind": "assembly", "ref": "out/graph_to.json"}, at=AT)
    _assert_summary(gdiff)
    assert gdiff["summary"]["changed"] == 1 and gdiff["summary"]["added"] == 0 and gdiff["summary"]["removed"] == 0
    gc = gdiff["changes"][0]
    assert gc["kind"] == "block" and gc["path"] == "placements/" + hit
    assert gc["after"]["text"].endswith("（改）")
    assert gc["before"]["source_refs"] and gc["before"]["source_refs"][0]["kind"] in ("point_unit", "computed_number", "quantity")
    assert gc["before"]["source_refs"][0]["path"]


# ============================================================ Q7 source refs + diff-source

def test_q7_source_refs_and_diff_source(tmp_path, core):
    root = _copy_fixture(tmp_path)
    rep = _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "run", "ref": "runs/po_demo/r2"}, at=AT)
    ch = next(c for c in rep["changes"] if c["state"] == "changed")
    b_refs = ch["before"]["source_refs"]
    a_refs = ch["after"]["source_refs"]
    bf = next(r for r in b_refs if r["kind"] == "run_fragment")
    assert bf["path"] == "runs/po_demo/r1/provenance.json" and bf["fragment_id"] == "frag_first"
    assert bf["locator"].startswith("utf16:") and bf["start"] < bf["end"] and bf["text_digest"] and bf["quote"] == "第一段原有文本。"
    bo = next(r for r in b_refs if r["kind"] == "run_output")
    assert bo["path"] == "runs/po_demo/r1/result.md" and bo["locator"] == "lines:3-3"
    assert bo["digest"] == _sha((root / "runs/po_demo/r1/result.md").read_bytes())
    af = next(r for r in a_refs if r["kind"] == "run_fragment")
    assert af["path"] == "runs/po_demo/r2/provenance.json" and af["quote"] == "第一段改过的文本。"
    added = next(c for c in rep["changes"] if c["state"] == "added")
    assert added["before"] is None and added["after"]["source_refs"][-1]["kind"] == "run_output"
    assert added["after"]["source_refs"][-1]["locator"] == "lines:5-5"
    removed = next(c for c in rep["changes"] if c["state"] == "removed")
    assert removed["after"] is None and removed["before"]["source_refs"][-1]["locator"] == "lines:7-7"

    sv = _ok(core, "diff-source", {"root": str(root), "report": rep, "change_id": ch["id"]})
    _js("nf-assembly-diff-source", sv)
    assert sv["summary"] == {"total": 4, "fresh": 4, "stale": 0, "missing": 0}, sv["summary"]
    assert sv["issues"] == []
    assert [s["side"] for s in sv["sources"]] == ["before", "before", "after", "after"]
    assert all(s["resolved"] is True for s in sv["sources"])
    assert any(s["kind"] == "run_fragment" and s["excerpt"] == "第一段原有文本。" for s in sv["sources"])
    assert any(s["kind"] == "run_fragment" and s["excerpt"] == "第一段改过的文本。" for s in sv["sources"])
    assert sv["report_id"] == rep["id"] and sv["change_id"] == ch["id"] and sv["path"] == ch["path"]
    assert sv["source_digest"] == _digest({k: v for k, v in sv.items() if k != "source_digest"})
    sv2 = _ok(core, "diff-source", {"root": str(root), "report": rep, "change_path": ch["path"], "side": "before"})
    assert [s["side"] for s in sv2["sources"]] == ["before", "before"] and sv2["summary"]["total"] == 2
    sa = _ok(core, "diff-source", {"root": str(root), "report": rep, "change_id": added["id"]})
    assert [s["kind"] for s in sa["sources"]] == ["run_output"] and sa["sources"][0]["state"] == "fresh"
    # 也支持按已保存报告 id（fixture root 内的 run 报告）
    saved_rep = _load(FIX / "run_report.json")
    sv_fixture = _ok(core, "diff-source", {"root": str(ROOT_FIX), "id": saved_rep["id"], "change_id": ch["id"]})
    assert sv_fixture["summary"]["fresh"] == 4 and sv_fixture["source_digest"] == sv["source_digest"]

    # stale：r2 产物已变（并重签 provenance）→ after 侧 stale + issues；before 仍 fresh
    d2 = root / "runs/po_demo/r2"
    new_text = "# 成本结论\n\n第一段改过的文本。\n\n新增段落。\n\n第二段保留。\n\n## 小结\n\n结论已变。\n"
    (d2 / "result.md").write_bytes(new_text.encode("utf-8"))
    prov = _load(d2 / "provenance.json")
    prov["artifact_digest"] = _sha(new_text.encode("utf-8"))
    prov["fragments"] = []
    _write(d2 / "provenance.json", prov)
    sv3 = _ok(core, "diff-source", {"root": str(root), "report": rep, "change_id": ch["id"]})
    after_states = [s["state"] for s in sv3["sources"] if s["side"] == "after"]
    assert "stale" in after_states, after_states
    assert sv3["summary"]["stale"] >= 1 and sv3["summary"]["fresh"] >= 1
    assert sv3["issues"] and all(i["code"] == "source_not_fresh" for i in sv3["issues"])

    # missing：output 报告删除 to.md → 该来源 missing（不伪造链接）
    orep = _build(core, root, {"kind": "output", "ref": "out/from.md"}, {"kind": "output", "ref": "out/to.md"}, at=AT)
    och = next(c for c in orep["changes"] if c["state"] == "changed")
    oref = och["before"]["source_refs"][0]
    assert oref["kind"] == "output_file" and oref["path"] == "out/from.md" and oref["locator"] == "lines:3-3"
    assert och["after"]["source_refs"][0]["locator"] == "lines:3-3"
    osv = _ok(core, "diff-source", {"root": str(root), "report": orep, "change_id": och["id"]})
    assert osv["summary"]["fresh"] == 2 and osv["summary"]["missing"] == 0 and osv["issues"] == []
    (root / "out/to.md").unlink()
    osv2 = _ok(core, "diff-source", {"root": str(root), "report": orep, "change_id": och["id"]})
    miss = [s for s in osv2["sources"] if s["state"] == "missing"]
    assert len(miss) == 1 and miss[0]["side"] == "after" and miss[0]["resolved"] is False and miss[0]["actual"] is None
    assert osv2["summary"]["missing"] == 1 and osv2["issues"]

    # card 来源：point_unit → fresh + excerpt（fixture root 里的 deck 报告）
    drep = _ok(core, "diff-show", {"root": str(ROOT_FIX), "id": "ad_1d336e14bc52e7a6"})
    dch = next(c for c in drep["changes"] if c["state"] == "changed")
    refs0 = dch["before"]["source_refs"]
    assert refs0 and refs0[0]["kind"] == "point_unit" and refs0[0]["path"].startswith("point-units/")
    dsv = _ok(core, "diff-source", {"root": str(ROOT_FIX), "id": drep["id"], "change_id": dch["id"]})
    assert dsv["summary"]["fresh"] == 2 and dsv["summary"]["missing"] == 0 and dsv["summary"]["stale"] == 0
    assert any(s["kind"] == "point_unit" and s["excerpt"] and "采用批处理后" in s["excerpt"] for s in dsv["sources"])
    # 不存在的 change id → NF-AD-001（不编造回源）
    _fail(core, "diff-source", {"root": str(root), "report": rep, "change_id": "chg_" + "0" * 16}, "NF-AD-001")


# ============================================================ Q8 summary consistency

def test_q8_summary_consistency_and_tamper_detection(tmp_path, core):
    root = _copy_fixture(tmp_path)
    reps = [_load(FIX / "run_report.json"), _load(FIX / "deck_report.json"), _load(FIX / "qa_report.json")]
    for rep in reps:
        _assert_summary(rep)
        v = _ok(core, "diff-verify", {"root": str(root), "report": rep})
        assert v["valid"] is True and v["issues"] == [] and v["current"] is True and v["stale"] is False
    assert len({r["report_digest"] for r in reps}) == 3 and len({r["id"] for r in reps}) == 3
    fresh = _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "run", "ref": "runs/po_demo/r2"}, at=AT)
    assert fresh["report_digest"] == reps[0]["report_digest"] and fresh["id"] == reps[0]["id"]
    # 改 summary → summary_mismatch（且 report_digest_mismatch）
    bad = copy.deepcopy(reps[0])
    bad["summary"]["changed"] += 1
    v = _ok(core, "diff-verify", {"root": str(root), "report": bad})
    codes = {i["code"] for i in v["issues"]}
    assert v["valid"] is False and "summary_mismatch" in codes and "report_digest_mismatch" in codes, codes
    # 改 line_diff → line_diff_mismatch
    bad2 = copy.deepcopy(reps[0])
    bad2["changes"][0]["line_diff"]["hunks"][0]["lines"][0]["op"] = "+"
    v2 = _ok(core, "diff-verify", {"root": str(root), "report": bad2})
    assert "line_diff_mismatch" in {i["code"] for i in v2["issues"]}
    # 改 before.digest → unit_digest_mismatch + change_id_mismatch
    bad3 = copy.deepcopy(reps[0])
    bad3["changes"][0]["before"]["digest"] = "0" * 64
    v3 = _ok(core, "diff-verify", {"root": str(root), "report": bad3})
    c3 = {i["code"] for i in v3["issues"]}
    assert "unit_digest_mismatch" in c3 and "change_id_mismatch" in c3, c3
    # 改 report_digest / id → 复算不符
    bad4 = copy.deepcopy(reps[0])
    bad4["report_digest"] = "0" * 64
    bad4["id"] = "ad_" + "0" * 16
    v4 = _ok(core, "diff-verify", {"root": str(root), "report": bad4})
    c4 = {i["code"] for i in v4["issues"]}
    assert "report_digest_mismatch" in c4 and "report_id_mismatch" in c4, c4


# ============================================================ Q9 identical / boundaries / bad inputs

def test_q9_identical_boundaries_and_bad_inputs(tmp_path, core):
    root = _fresh_root(tmp_path)
    r = _build(core, root, {"kind": "output", "ref": "out/from.md"}, {"kind": "output", "ref": "out/from.md"})
    _assert_summary(r)
    assert r["summary"]["identical"] is True and r["changes"] == [] and r["summary"]["total_changes"] == 0
    e = _build(core, root, {"kind": "output", "ref": "out/empty.md"}, {"kind": "output", "ref": "out/empty.md"})
    _assert_summary(e)
    assert e["summary"]["identical"] is True and e["changes"] == [] and e["inputs"]["from"]["units"] == 0
    # 仅尾空白差异：digest 不同但块相同 → 不得冒充 identical；显式 kind=assembly path=$ changed + 行级差异
    (root / "out/ws1.md").write_bytes(b"a\n")
    (root / "out/ws2.md").write_bytes(b"a\n\n")
    w = _build(core, root, {"kind": "output", "ref": "out/ws1.md"}, {"kind": "output", "ref": "out/ws2.md"})
    _assert_summary(w)
    assert w["summary"]["identical"] is False and w["summary"]["changed"] == 1
    assert [(c["kind"], c["state"], c["path"]) for c in w["changes"]] == [("assembly", "changed", "$")]
    assert w["inputs"]["from"]["digest"] != w["inputs"]["to"]["digest"]
    assert w["summary"]["changed_kinds"]["assembly"] == 1
    _verify_line_diff(w["changes"][0]["line_diff"], "a\n", "a\n\n")
    # 形态/对齐策略不一致 → NF-AD-016（不按整篇文本硬比冒充按块对齐）
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "output", "ref": "out/from.md"},
                                 "to": {"kind": "assembly", "ref": "out/deck_to.json"}}, "NF-AD-016")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "assembly", "ref": "out/deck_to.json"},
                                 "to": {"kind": "assembly", "ref": "out/qaset_to.json"}}, "NF-AD-016")
    # 坏请求
    _fail(core, "diff-build", {"from": {"kind": "output", "ref": "out/from.md"}, "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-001")
    _fail(core, "diff-build", {"root": str(root), "from": "out/from.md", "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-001")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "weird", "ref": "x"}, "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-001")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "output", "ref": "../escape.md"}, "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-002")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "output", "ref": "C:/abs.md"}, "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-002")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "output", "ref": "out\\from.md"}, "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-002")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "output", "ref": "out/nope.md"}, "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-002")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "output", "ref": "out/from.md", "form": "cards"},
                                 "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-004")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "output", "ref": "out/from.md", "digest": "0" * 64},
                                 "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-003")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "output", "ref": "out/from.md"}, "to": {"kind": "output", "ref": "out/to.md"}, "context": 11}, "NF-AD-001")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "output", "ref": "out/from.md"}, "to": {"kind": "output", "ref": "out/to.md"}, "context": -1}, "NF-AD-001")
    # 坏 JSON / 未知 schema / 非 object / 缺必填
    (root / "out/bad.json").write_bytes(b"{not json")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "output", "ref": "out/bad.json"}, "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-004")
    (root / "out/unknown.json").write_text(json.dumps({"schema": "nf-nope/1"}), encoding="utf-8")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "assembly", "ref": "out/unknown.json"}, "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-004")
    (root / "out/list.json").write_text("[1,2]", encoding="utf-8")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "assembly", "ref": "out/list.json"}, "to": {"kind": "output", "ref": "out/to.md"}}, "NF-AD-004")
    # run：未完成 / 缺 provenance / 产物被改
    badrun = root / "runs/po_demo/bad1"
    shutil.copytree(root / "runs/po_demo/r1", badrun)
    rj = _load(badrun / "run.json")
    rj["status"] = "stopped"
    _write(badrun / "run.json", rj)
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "run", "ref": "runs/po_demo/bad1"},
                                 "to": {"kind": "run", "ref": "runs/po_demo/r1"}}, "NF-AD-004")
    badrun2 = root / "runs/po_demo/bad2"
    shutil.copytree(root / "runs/po_demo/r1", badrun2)
    (badrun2 / "provenance.json").unlink()
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "run", "ref": "runs/po_demo/bad2"},
                                 "to": {"kind": "run", "ref": "runs/po_demo/r1"}}, "NF-AD-004")
    badrun3 = root / "runs/po_demo/bad3"
    shutil.copytree(root / "runs/po_demo/r1", badrun3)
    (badrun3 / "result.md").write_bytes(b"tampered\n")
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "run", "ref": "runs/po_demo/bad3"},
                                 "to": {"kind": "run", "ref": "runs/po_demo/r1"}}, "NF-AD-003")
    # 被改 deck digest → NF-AD-003；重复对齐键 → NF-AD-004
    deck_bad = _load(root / "out/deck_to.json")
    deck_bad["cards"][1]["body"] = "tampered"
    _write(root / "out/deck_bad.json", deck_bad)
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "assembly", "ref": "out/deck_bad.json"},
                                 "to": {"kind": "assembly", "ref": "out/deck_to.json"}}, "NF-AD-003")
    dup = {"schema": "nf-qa-set/1", "id": "qaset_00000000000000aa", "title": "x", "items": [
        {"id": "qa_aaaaaaaaaaaaaaaa", "question": "q", "answer": "a", "status": "candidate"},
        {"id": "qa_aaaaaaaaaaaaaaaa", "question": "q2", "answer": "a2", "status": "candidate"}]}
    _fail(core, "diff-build", {"root": str(root), "from": {"kind": "assembly", "doc": dup},
                                 "to": {"kind": "assembly", "doc": dup}}, "NF-AD-004")
    # 内联 doc 同内容 → identical；不同 → changed
    okdup = {"schema": "nf-qa-set/1", "id": "qaset_00000000000000bb", "title": "x", "items": [
        {"id": "qa_aaaaaaaaaaaaaaaa", "question": "q", "answer": "a", "status": "candidate"}]}
    okdup2 = copy.deepcopy(okdup)
    okdup2["items"][0]["answer"] = "a2"
    i1 = _build(core, root, {"kind": "assembly", "doc": okdup}, {"kind": "assembly", "doc": copy.deepcopy(okdup)})
    _assert_summary(i1)
    assert i1["summary"]["identical"] is True and i1["inputs"]["from"]["ref"] == "inline" and i1["inputs"]["from"]["artifact_digest"] is None
    i2 = _build(core, root, {"kind": "assembly", "doc": okdup}, {"kind": "assembly", "doc": okdup2})
    _assert_summary(i2)
    assert i2["summary"]["changed"] == 1 and i2["align"]["strategy"] == "qa_id"
    # show/verify 不存在/坏 id
    _fail(core, "diff-show", {"root": str(root), "id": "ad_" + "0" * 16}, "NF-AD-006")
    _fail(core, "diff-show", {"root": str(root), "id": "../x"}, "NF-AD-001")
    _fail(core, "diff-show", {"root": str(root)}, "NF-AD-001")
    _fail(core, "diff-verify", {"root": str(root), "id": "ad_" + "0" * 16}, "NF-AD-006")
    _fail(core, "diff-list", {}, "NF-AD-001")
    _fail(core, "diff-acceptance-list", {}, "NF-AD-001")


# ============================================================ Q10 explicit accept lifecycle

def test_q10_explicit_accept_lifecycle_no_default_and_stale_tamper(tmp_path, core):
    root = _fresh_root(tmp_path)
    rep = _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "run", "ref": "runs/po_demo/r2"}, at=AT)
    saved = _ok(core, "diff-save", {"root": str(root), "report": rep, "confirm": True, "reason": "matrix run diff", "at": AT, "by": "tester"})
    _js("nf-assembly-diff-save", saved)
    assert saved["saved"] is True and saved["already"] is False and saved["confirm"] is True
    assert saved["path"] == "assembly-diffs/" + rep["id"] + ".json" and saved["report"]["id"] == rep["id"]
    # 比较/保存绝不创建接受记录或交付指针
    assert not (root / "delivery-acceptances").exists()
    assert _ok(core, "diff-acceptance-list", {"root": str(root)})["current"] is None
    _fail(core, "diff-acceptance-show", {"root": str(root)}, "NF-AD-015")
    # 缺 side / 坏 side → NF-AD-011；缺 confirm / confirm=false → NF-AD-012；零写
    _fail(core, "diff-accept", {"root": str(root), "id": rep["id"], "confirm": True}, "NF-AD-011")
    _fail(core, "diff-accept", {"root": str(root), "id": rep["id"], "side": "both", "confirm": True}, "NF-AD-011")
    _fail(core, "diff-accept", {"root": str(root), "id": rep["id"], "side": "to"}, "NF-AD-012")
    _fail(core, "diff-accept", {"root": str(root), "id": rep["id"], "side": "to", "confirm": False}, "NF-AD-012")
    assert not (root / "delivery-acceptances").exists()
    # 显式 side=from + confirm → 记录 + 指针
    rec = _ok(core, "diff-accept", {"root": str(root), "id": rep["id"], "side": "from", "confirm": True, "reason": "pick r1", "by": "tester", "at": AT2})
    _js("nf-diff-accept", rec)
    assert rec["schema"] == "nf-diff-accept/1" and rec["side"] == "from" and rec["accepted_by"] == "tester" and rec["at"] == AT2
    assert rec["report_id"] == rep["id"] and rec["report_digest"] == rep["report_digest"]
    assert rec["chosen"] == {"kind": "run", "ref": "runs/po_demo/r1", "digest": rep["inputs"]["from"]["digest"], "form": "longform"}
    assert rec["other"]["ref"] == "runs/po_demo/r2"
    assert rec["report_summary"]["changed"] == 1 and rec["report_summary"]["identical"] is False
    assert rec["id"] == "ac_" + _digest({"report_digest": rep["report_digest"], "side": "from"})[:16]
    assert rec["accept_digest"] == _digest({k: v for k, v in rec.items() if k != "accept_digest"})
    assert (root / "delivery-acceptances" / (rec["id"] + ".json")).is_file()
    ptr = _load(root / "delivery-acceptances/current.json")
    assert ptr["schema"] == "nf-delivery-pointer/1" and ptr["acceptance_id"] == rec["id"] and ptr["side"] == "from"
    assert ptr["chosen"]["ref"] == "runs/po_demo/r1" and ptr["report_digest"] == rep["report_digest"]
    assert ptr["pointer_digest"] == _digest({k: v for k, v in ptr.items() if k != "pointer_digest"})
    rp = root / "assembly-diffs" / (rep["id"] + ".json")
    rbytes = rp.read_bytes()
    # 同 report+side 重复 accept（不同 at/by/reason）→ 幂等：同 id/at/digest，不重写、不多文件、指针不变
    rec2 = _ok(core, "diff-accept", {"root": str(root), "id": rep["id"], "side": "from", "confirm": True, "reason": "again", "by": "other", "at": AT})
    assert rec2 == rec
    assert len(list((root / "delivery-acceptances").glob("ac_*.json"))) == 1
    assert _load(root / "delivery-acceptances/current.json")["acceptance_id"] == rec["id"]
    # 显式换侧 → 新记录 + 指针移动 + 旧记录保留
    rec_to = _ok(core, "diff-accept", {"root": str(root), "id": rep["id"], "side": "to", "confirm": True, "reason": "pick r2", "by": "tester", "at": AT2})
    _js("nf-diff-accept", rec_to)
    assert rec_to["id"] != rec["id"] and rec_to["side"] == "to" and rec_to["chosen"]["ref"] == "runs/po_demo/r2"
    assert (root / "delivery-acceptances" / (rec["id"] + ".json")).is_file()
    assert _load(root / "delivery-acceptances/current.json")["side"] == "to"
    al = _ok(core, "diff-acceptance-list", {"root": str(root)})
    _js("nf-diff-acceptance-list", al)
    assert al["count"] == 2 and al["current"]["valid"] is True and al["current"]["pointer"]["acceptance_id"] == rec_to["id"]
    assert {a["id"] for a in al["acceptances"]} == {rec["id"], rec_to["id"]} and all(a["valid"] for a in al["acceptances"])
    assert _ok(core, "diff-acceptance-show", {"root": str(root)})["id"] == rec_to["id"]
    assert _ok(core, "diff-acceptance-show", {"root": str(root), "id": rec["id"]})["side"] == "from"
    _fail(core, "diff-acceptance-show", {"root": str(root), "id": "ac_" + "0" * 16}, "NF-AD-015")
    # 再比较/再保存：绝不改指针；旧报告字节不变
    _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "run", "ref": "runs/po_demo/r2"}, at=AT2)
    s2 = _ok(core, "diff-save", {"root": str(root), "report": rep, "confirm": True, "reason": "again"})
    assert s2["already"] is True
    assert _load(root / "delivery-acceptances/current.json")["acceptance_id"] == rec_to["id"]
    assert rp.read_bytes() == rbytes
    # 被改报告 → accept 拒 NF-AD-005；指针不动；verify valid=false
    good_rep = rp.read_bytes()
    tam = _load(rp)
    tam["changes"][0]["after"]["text"] = "TAMPERED"
    _write(rp, tam)
    _fail(core, "diff-accept", {"root": str(root), "id": rep["id"], "side": "to", "confirm": True}, "NF-AD-005")
    assert _load(root / "delivery-acceptances/current.json")["acceptance_id"] == rec_to["id"]
    assert _ok(core, "diff-verify", {"root": str(root), "id": rep["id"]})["valid"] is False
    rp.write_bytes(good_rep)
    # 被改接受记录 → show/list 标 invalid；同 report+side 再 accept → NF-AD-014（不覆盖损坏记录）
    ap = root / "delivery-acceptances" / (rec_to["id"] + ".json")
    good_rec = ap.read_bytes()
    ar = _load(ap)
    ar["reason"] = "TAMPERED"
    _write(ap, ar)
    _fail(core, "diff-acceptance-show", {"root": str(root), "id": rec_to["id"]}, "NF-AD-014")
    al2 = _ok(core, "diff-acceptance-list", {"root": str(root)})
    row = next(a for a in al2["acceptances"] if a["id"] == rec_to["id"])
    assert row["valid"] is False and row["issues_count"] >= 1
    _fail(core, "diff-accept", {"root": str(root), "id": rep["id"], "side": "to", "confirm": True}, "NF-AD-014")
    ap.write_bytes(good_rec)
    assert _load(root / "delivery-acceptances/current.json")["acceptance_id"] == rec_to["id"]
    # stale：r2 产物已变 → accept 拒 NF-AD-013；指针不动；旧报告仍 valid 但 stale
    d2 = root / "runs/po_demo/r2"
    new_text = "# 成本结论\n\n又变了。\n"
    (d2 / "result.md").write_bytes(new_text.encode("utf-8"))
    prov = _load(d2 / "provenance.json")
    prov["artifact_digest"] = _sha(new_text.encode("utf-8"))
    prov["fragments"] = []
    _write(d2 / "provenance.json", prov)
    _fail(core, "diff-accept", {"root": str(root), "id": rep["id"], "side": "to", "confirm": True}, "NF-AD-013")
    assert _load(root / "delivery-acceptances/current.json")["acceptance_id"] == rec_to["id"]
    v = _ok(core, "diff-verify", {"root": str(root), "id": rep["id"]})
    assert v["valid"] is True and v["stale"] is True and v["current"] is False
    assert any(c["side"] == "to" and c["match"] is False and c["resolved"] is True for c in v["inputs_checked"])
    # 被改 current 指针 → list current.valid=false；show current → NF-AD-014
    pp = root / "delivery-acceptances/current.json"
    pr = _load(pp)
    pr["side"] = "from"
    _write(pp, pr)
    al3 = _ok(core, "diff-acceptance-list", {"root": str(root)})
    assert al3["current"]["valid"] is False and al3["current"]["issues"]
    _fail(core, "diff-acceptance-show", {"root": str(root)}, "NF-AD-014")



# ============================================================ Q11 verify / list / save conflict / tamper / stale

def test_q11_verify_list_save_conflict_and_tamper(tmp_path, core):
    root = _copy_fixture(tmp_path)
    saved = _load(FIX / "run_report.json")
    rid = saved["id"]
    v = _ok(core, "diff-verify", {"root": str(root), "id": rid})
    assert v["valid"] is True and v["current"] is True and v["stale"] is False and v["issues"] == []
    lst = _ok(core, "diff-list", {"root": str(root)})
    assert lst["count"] == 3 and all(r["valid"] for r in lst["reports"]) and lst["invalid"] == []
    # verify 不给 root：current/stale 为 null（不假装核对当前输入）
    v0 = _ok(core, "diff-verify", {"report": saved})
    assert v0["valid"] is True and v0["current"] is None and v0["stale"] is None and v0["inputs_checked"] == []
    # 被改的已保存报告：show 拒 NF-AD-005；verify valid=false；list valid=false；save 拒且零写
    rp = root / "assembly-diffs" / (rid + ".json")
    orig = rp.read_bytes()
    t = _load(rp)
    t["changes"][0]["after"]["text"] = "TAMPERED"
    _write(rp, t)
    _fail(core, "diff-show", {"root": str(root), "id": rid}, "NF-AD-005")
    v2 = _ok(core, "diff-verify", {"root": str(root), "id": rid})
    assert v2["valid"] is False and any(i["code"] == "report_digest_mismatch" for i in v2["issues"])
    lst2 = _ok(core, "diff-list", {"root": str(root)})
    row = next(r for r in lst2["reports"] if r["id"] == rid)
    assert row["valid"] is False and row["issues_count"] >= 1
    snap = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    _fail(core, "diff-save", {"root": str(root), "report": _load(rp), "confirm": True, "reason": "x"}, "NF-AD-005")
    _fail(core, "diff-save", {"root": str(root), "report": saved, "confirm": False, "reason": "x"}, "NF-AD-007")
    _fail(core, "diff-save", {"root": str(root), "report": saved, "confirm": True, "reason": "  "}, "NF-AD-008")
    snap2 = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    assert snap == snap2, "保存被拒时不得写盘"
    rp.write_bytes(orig)
    # 同 id 同内容 → already=true；同 id 已存在但被改/损坏 → NF-AD-009 不覆盖
    s = _ok(core, "diff-save", {"root": str(root), "report": saved, "confirm": True, "reason": "again"})
    assert s["already"] is True and s["saved"] is True and s["path"] == "assembly-diffs/" + rid + ".json"
    t = _load(rp)
    t["summary"]["changed"] = 99
    _write(rp, t)
    bad = rp.read_bytes()
    _fail(core, "diff-save", {"root": str(root), "report": saved, "confirm": True, "reason": "x"}, "NF-AD-009")
    assert rp.read_bytes() == bad, "同 id 冲突/损坏的旧报告不得被覆盖"
    rp.write_bytes(orig)
    # 坏文件 / 错文件名 → list 在 invalid[] 列出，不静默跳过
    (root / "assembly-diffs" / "ad_0000000000000000.json").write_text("{bad json", encoding="utf-8")
    _write(root / "assembly-diffs" / "ad_zzzzzzzzzzzzzzzz.json", saved)
    lst3 = _ok(core, "diff-list", {"root": str(root)})
    inv = {(x["path"].split("/")[-1], x["code"]) for x in lst3["invalid"]}
    assert ("ad_0000000000000000.json", "bad_json") in inv
    assert ("ad_zzzzzzzzzzzzzzzz.json", "bad_report_id") in inv
    assert lst3["count"] == len(lst3["reports"]) == 4
    # stale：改 from 输入（r1 result.md + provenance 重签）→ 旧报告仍 valid，但 current=false / stale=true
    d1 = root / "runs/po_demo/r1"
    new_text = "# 成本结论\n\n第一段原文已变。\n"
    (d1 / "result.md").write_bytes(new_text.encode("utf-8"))
    prov = _load(d1 / "provenance.json")
    prov["artifact_digest"] = _sha(new_text.encode("utf-8"))
    prov["fragments"] = []
    _write(d1 / "provenance.json", prov)
    v3 = _ok(core, "diff-verify", {"root": str(root), "id": rid})
    assert v3["valid"] is True and v3["current"] is False and v3["stale"] is True
    assert any(c["side"] == "from" and c["resolved"] is True and c["match"] is False for c in v3["inputs_checked"])
    assert any(c["side"] == "to" and c["match"] is True for c in v3["inputs_checked"])
    # 旧报告仍可 show，digest 不变（旧报告是当时证据，不被当前输入改写）
    shown = _ok(core, "diff-show", {"root": str(root), "id": rid})
    assert shown["report_digest"] == saved["report_digest"]
    # 删除输入 → verify stale 且 inputs_checked resolved=false error 非空
    shutil.rmtree(d1)
    v4 = _ok(core, "diff-verify", {"root": str(root), "id": rid})
    assert v4["valid"] is True and v4["stale"] is True
    fi = next(c for c in v4["inputs_checked"] if c["side"] == "from")
    assert fi["resolved"] is False and fi["match"] is False and fi["error"]


# ============================================================ Q12 CLI / MCP / Studio static / consent

def test_q12_cli_mcp_studio_static_and_consent(tmp_path, core):
    p = run_cli("diff", "--help")
    assert p.returncode == 0
    for w in ("build", "show", "verify", "list", "save", "accept", "acceptances", "acceptance", "source"):
        assert w in p.stdout, w
    p2 = run_cli("diff", "build", "--help")
    assert p2.returncode == 0
    for w in ("--from", "--to", "--from-form", "--to-form", "--context", "--save", "--confirm", "--reason", "--by", "--at"):
        assert w in p2.stdout, w
    p3 = run_cli("diff", "accept", "--help")
    assert p3.returncode == 0 and "--side" in p3.stdout and "--confirm" in p3.stdout and "--reason" in p3.stdout
    p4 = run_cli("diff", "source", "--help")
    assert p4.returncode == 0 and "--change" in p4.stdout and "--change-path" in p4.stdout

    root = _fresh_root(tmp_path)
    # CLI human 输出：一眼看出改了什么（标记 + hunks + 来源）
    env = run_cli("diff", "build", "--root", str(root), "--from", "run:runs/po_demo/r1", "--to", "run:runs/po_demo/r2", "--at", AT)
    assert env.returncode == 0, env.stderr
    out = env.stdout
    for needle in ("[CHANGED]", "[ADDED]", "[REMOVED]", "@@", "myers", "report_digest", "- 第一段原有文本。", "+ 第一段改过的文本。",
                  "+ 新增段落。", "- 将被删除的段落。", "[SOURCE before]", "[SOURCE after]"):
        assert needle in out, (needle, out[:800])
    # CLI 与 core 同输入 → 同 report_digest/id
    rep_cli = _cli_ok("diff", "build", "--root", str(root), "--from", "run:runs/po_demo/r1", "--to", "run:runs/po_demo/r2", "--at", AT)
    rep_core = _build(core, root, {"kind": "run", "ref": "runs/po_demo/r1"}, {"kind": "run", "ref": "runs/po_demo/r2"}, at=AT)
    assert rep_cli["report_digest"] == rep_core["report_digest"] and rep_cli["id"] == rep_core["id"]
    assert rep_cli["changes"] == rep_core["changes"]
    # 操作符无前缀推断：runs/... → run；*.md → output
    guess = _cli_ok("diff", "build", "--root", str(root), "--from", "output:out/from.md", "--to", "output:out/to.md")
    assert guess["inputs"]["from"]["kind"] == "output" and guess["align"]["strategy"] == "section_block"
    # --save 缺 --confirm / 空 --reason → NF-AD-007/008
    e1 = _cli_err("diff", "build", "--root", str(root), "--from", "run:runs/po_demo/r1", "--to", "run:runs/po_demo/r2", "--save")
    assert e1["error"]["code"] == "NF-AD-007"
    e2 = _cli_err("diff", "build", "--root", str(root), "--from", "run:runs/po_demo/r1", "--to", "run:runs/po_demo/r2", "--save", "--confirm")
    assert e2["error"]["code"] == "NF-AD-008"
    assert not (root / "assembly-diffs").exists()
    # CLI build --save --confirm --reason → 保存；未产生接受记录/指针
    saved_wrap = _cli_ok("diff", "build", "--root", str(root), "--from", "run:runs/po_demo/r1", "--to", "run:runs/po_demo/r2", "--at", AT,
                         "--save", "--confirm", "--reason", "cli save", "--by", "tester")
    assert saved_wrap["saved"]["saved"] is True and saved_wrap["saved"]["already"] is False
    assert saved_wrap["report"]["id"] == rep_cli["id"]
    assert not (root / "delivery-acceptances").exists()
    # CLI show / verify / list
    shown = _cli_ok("diff", "show", rep_cli["id"], "--root", str(root))
    assert shown["report_digest"] == rep_cli["report_digest"]
    env_v = run_cli("--json", "diff", "verify", rep_cli["id"], "--root", str(root)).envelope()
    assert env_v["result"]["valid"] is True and env_v["result"]["current"] is True and env_v["result"]["stale"] is False
    listed = _cli_ok("diff", "list", "--root", str(root))
    assert listed["count"] == 1 and listed["reports"][0]["id"] == rep_cli["id"] and listed["invalid"] == []
    # CLI source 与 core 同 source_digest
    ch = next(c for c in rep_cli["changes"] if c["state"] == "changed")
    src_cli = _cli_ok("diff", "source", rep_cli["id"], "--root", str(root), "--change", ch["id"])
    src_core = _ok(core, "diff-source", {"root": str(root), "id": rep_cli["id"], "change_id": ch["id"]})
    assert src_cli["source_digest"] == src_core["source_digest"] and src_cli["summary"]["fresh"] == 4
    # CLI accept：缺 --confirm → NF-AD-012；坏 side 被 argparse 挡（用法错误，不默认选边）
    e3 = _cli_err("diff", "accept", rep_cli["id"], "--side", "to", "--root", str(root))
    assert e3["error"]["code"] == "NF-AD-012"
    e4 = _cli_env("diff", "accept", rep_cli["id"], "--side", "both", "--root", str(root), "--confirm")
    assert e4["exit"] != 0 and e4["ok"] is False
    assert not (root / "delivery-acceptances").exists()
    rec = _cli_ok("diff", "accept", rep_cli["id"], "--side", "from", "--root", str(root), "--confirm", "--reason", "cli accept", "--by", "tester", "--at", AT2)
    _js("nf-diff-accept", rec)
    assert rec["side"] == "from" and rec["accepted_by"] == "tester" and rec["chosen"]["ref"] == "runs/po_demo/r1"
    rec_again = _cli_ok("diff", "accept", rep_cli["id"], "--side", "from", "--root", str(root), "--confirm")
    assert rec_again["id"] == rec["id"] and rec_again["at"] == rec["at"] and rec_again["accept_digest"] == rec["accept_digest"]
    assert len(list((root / "delivery-acceptances").glob("ac_*.json"))) == 1
    accs = _cli_ok("diff", "acceptances", "--root", str(root))
    assert accs["count"] == 1 and accs["current"]["valid"] is True and accs["current"]["pointer"]["acceptance_id"] == rec["id"]
    one = _cli_ok("diff", "acceptance", "--root", str(root))
    assert one["id"] == rec["id"] and one["side"] == "from"
    one2 = _cli_ok("diff", "acceptance", rec["id"], "--root", str(root))
    assert one2["accept_digest"] == rec["accept_digest"]
    # CLI 只读命令不改 root：build/show/verify/list/source 前后文件集合一致
    before = {q.relative_to(root).as_posix(): q.read_bytes() for q in sorted(root.rglob("*")) if q.is_file()}
    _cli_ok("diff", "build", "--root", str(root), "--from", "run:runs/po_demo/r1", "--to", "run:runs/po_demo/r2")
    _cli_ok("diff", "show", rep_cli["id"], "--root", str(root))
    _cli_ok("diff", "verify", rep_cli["id"], "--root", str(root))
    _cli_ok("diff", "list", "--root", str(root))
    _cli_ok("diff", "source", rep_cli["id"], "--root", str(root), "--change", ch["id"])
    _cli_ok("diff", "acceptances", "--root", str(root))
    after = {q.relative_to(root).as_posix(): q.read_bytes() for q in sorted(root.rglob("*")) if q.is_file()}
    assert before == after

    # MCP 测试类静态存在
    mcp_test = (REPO / "desktop/tests/test_mcp_ops.py").read_text(encoding="utf-8")
    assert "class TestAssemblyDiffMcp" in mcp_test
    for op in ("diff-build", "diff-show", "diff-verify", "diff-list", "diff-save", "diff-accept", "diff-acceptance-list",
               "diff-acceptance-show", "diff-source"):
        assert op in mcp_test, op

    # Studio 静态面（本机 WinUI 构建 / UI smoke / 屏幕阅读器实测未跑）
    win = REPO / "app/windows/src"
    svc = (win / "NFStudio.App.Core/DiffService.cs").read_text(encoding="utf-8")
    for op in ("diff-build", "diff-show", "diff-verify", "diff-list", "diff-save", "diff-accept",
               "diff-acceptance-list", "diff-acceptance-show", "diff-source"):
        assert op in svc, op
    assert "class DiffService" in svc and "confirm" in svc and "side" in svc and "ParseInput" in svc
    xaml = (win / "NFStudio.App/Pages/DiffPage.xaml").read_text(encoding="utf-8")
    for needle in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "TabIndex", "Foreground",
                   "[CHANGED]", "[ADDED]", "[REMOVED]", "[IDENTICAL]", "line_diff", "hunk", "source_refs", "report_digest",
                   "identical", "before", "after", "from", "to", "NF-AD-011", "NF-AD-012", "NF-AD-013", "NF-AD-005",
                   "未跑", 'AutomationProperties.LiveSetting="Polite"', 'GuideKey="UxCode_Studio_DiffGuide"'):
        assert needle in xaml, needle
    cs = (win / "NFStudio.App/Pages/DiffPage.xaml.cs").read_text(encoding="utf-8")
    # P1-4：DiffPage 旧文案迁入 zh-CN resw（经 UxText 读取）；静态锚点合并该页引用的 zh 资源值检查。
    resw_root = ET.parse(win / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot()
    resw_zh = {d.attrib["name"]: (d.findtext("value") or "") for d in resw_root.findall("data")}
    diff_keys = list(dict.fromkeys(re.findall(r'UxText\.(?:Get|Format)\("([^"]+)"', cs)))
    missing = [k for k in diff_keys if k not in resw_zh]
    assert not missing, missing
    cs_text = cs + "\n" + "\n".join(resw_zh[k] for k in diff_keys)
    for needle in ("AppServices.Diff.Build", "AppServices.Diff.Show", "AppServices.Diff.Verify", "AppServices.Diff.List",
                   "AppServices.Diff.Save", "AppServices.Diff.Accept", "AppServices.Diff.ListAcceptances", "AppServices.Diff.Source",
                   "VirtualKey.Escape", "VirtualKey.Enter", "NF-AD-005", "NF-AD-007", "NF-AD-008", "NF-AD-011", "NF-AD-012",
                   "NF-AD-013", "line_diff", "source_refs", "[CHANGED]", "[ADDED]", "[REMOVED]", "[IDENTICAL]"):
        assert needle in cs_text, needle
    appsvc = "\n".join((win / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "DiffService? Diff" in appsvc and "new DiffService(_client, home)" in appsvc and "_next.Diff = new DiffService(_client, home);" in appsvc
    mwx = (win / "NFStudio.App/MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "NFStudio.App/MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert 'x:Name="DiffNav"' in mwx and "OnDiff" in mwx
    assert "OnDiff" in mwcs and "typeof(DiffPage)" in mwcs
    cli_doc = (REPO / "app/docs/CLI.md").read_text(encoding="utf-8")
    assert "WinUI 构建 / UI smoke / 屏幕阅读器实测未跑" in cli_doc
    plan = (REPO / ".nf-logs/plans/2026-12-15_V6-43_ASSEMBLY_DIFF_TOP_BENCHMARK.md").read_text(encoding="utf-8")
    assert "WinUI" in plan and "未跑" in plan


# ============================================================ Q13 performance: 10k blocks, 10k lines, pathological fallback

def test_q13_perf_10k_blocks_10k_lines_and_exact_false_fallback(tmp_path, core):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    import time
    root = tmp_path / "root"
    root.mkdir()
    n = 10000
    blocks_a = ["段落 %05d：内容内容内容" % i for i in range(n)]
    blocks_b = list(blocks_a)
    blocks_b[5000] = "段落 05000：被改写的内容。"
    a_text = "# 大文档\n\n" + "\n\n".join(blocks_a) + "\n"
    b_text = "# 大文档\n\n" + "\n\n".join(blocks_b) + "\n"
    (root / "big_a.md").write_bytes(a_text.encode("utf-8"))
    (root / "big_b.md").write_bytes(b_text.encode("utf-8"))
    t0 = time.perf_counter()
    rep = _build(core, root, {"kind": "output", "ref": "big_a.md"}, {"kind": "output", "ref": "big_b.md"}, at=AT)
    dt = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v6_43_e2e.dt.max", budget_ms=20000.0, metric="max", samples_ms=[(dt) * 1000.0], environment=_perf_env))
    _assert_summary(rep)
    assert rep["summary"]["changed"] == 1 and rep["summary"]["added"] == 0 and rep["summary"]["removed"] == 0
    assert rep["inputs"]["from"]["units"] == n + 1 and rep["inputs"]["to"]["units"] == n + 1
    ch = rep["changes"][0]
    assert ch["path"].endswith("/blocks/5000") and ch["before"]["text"] == blocks_a[5000]
    _verify_line_diff(ch["line_diff"], blocks_a[5000], blocks_b[5000])

    # 单块 10k 行，改中间一行（公共前后缀裁剪 + Myers → 快、exact）
    lines_a = ["第 %05d 行 内容" % i for i in range(1, 10001)]
    lines_b = list(lines_a)
    lines_b[6000] = "第 06001 行 改了"
    la = "\n".join(lines_a) + "\n"
    lb = "\n".join(lines_b) + "\n"
    (root / "lines_a.md").write_bytes(la.encode("utf-8"))
    (root / "lines_b.md").write_bytes(lb.encode("utf-8"))
    t0 = time.perf_counter()
    r2 = _build(core, root, {"kind": "output", "ref": "lines_a.md"}, {"kind": "output", "ref": "lines_b.md"}, context=2, at=AT)
    dt2 = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v6_43_e2e.dt2.max", budget_ms=20000.0, metric="max", samples_ms=[(dt2) * 1000.0], environment=_perf_env))
    c2 = r2["changes"][0]
    ld = c2["line_diff"]
    assert ld["exact"] is True and ld["algorithm"] == "myers"
    assert ld["stats"] == {"added": 1, "removed": 1, "equal": 9999}, ld["stats"]
    assert len(ld["hunks"]) == 1
    assert [x["op"] for x in ld["hunks"][0]["lines"]] == [" ", " ", "-", "+", " ", " "]
    assert (ld["hunks"][0]["a_start"], ld["hunks"][0]["a_count"]) == (5999, 5)
    _verify_line_diff(ld, la, lb)
    # verify 10k 块报告（复算 summary/changes/line_diff + 重读输入）也要在预算内
    t0 = time.perf_counter()
    v = _ok(core, "diff-verify", {"root": str(root), "report": rep})
    dt3 = time.perf_counter() - t0
    assert v['valid'] is True and v['current'] is True, (dt3, v['issues'][:1])
    perf_results.append(perf_gate.check_samples("v6_43_e2e.dt3.max", budget_ms=30000.0, metric="max", samples_ms=[(dt3) * 1000.0], environment=_perf_env))

    # 病态输入：1500 行 → 1500 行完全不同（D>MAX_D）→ 显式 exact=false 退化，仍可还原、可 verify、不 OOM
    pa = "\n".join("a%05d" % i for i in range(1500)) + "\n"
    pb = "\n".join("b%05d" % i for i in range(1500)) + "\n"
    (root / "path_a.md").write_bytes(pa.encode("utf-8"))
    (root / "path_b.md").write_bytes(pb.encode("utf-8"))
    t0 = time.perf_counter()
    r3 = _build(core, root, {"kind": "output", "ref": "path_a.md"}, {"kind": "output", "ref": "path_b.md"}, at=AT)
    dt4 = time.perf_counter() - t0
    perf_results.append(perf_gate.check_samples("v6_43_e2e.dt4.max", budget_ms=20000.0, metric="max", samples_ms=[(dt4) * 1000.0], environment=_perf_env))
    c3 = r3["changes"][0]
    ld3 = c3["line_diff"]
    assert ld3["exact"] is False, "D 超过上限必须显式 exact=false，不冒充最短脚本"
    assert ld3["stats"]["added"] == 1500 and ld3["stats"]["removed"] == 1500
    assert len(ld3["hunks"]) == 1 and ld3["hunks"][0]["a_count"] == 1500 and ld3["hunks"][0]["b_count"] == 1500
    _verify_line_diff(ld3, pa, pb)
    v3 = _ok(core, "diff-verify", {"root": str(root), "report": r3})
    assert v3["valid"] is True
    perf_gate.enforce(perf_results)


# ============================================================ Q14 regressions: old semantics untouched

def test_q14_regressions_old_semantics_and_untouched(tmp_path, core):
    for stem in ("nf-rebuild-report", "nf-change-impact", "nf-form-preview", "nf-card-deck", "nf-qa-set",
                 "nf-regression-report", "nf-regression-suite", "nf-run-state", "nf-projection-graph",
                 "nf-projection-spec", "nf-input-fingerprint-lock", "nf-environment-fingerprint"):
        p = REPO / "app/fixtures/schema/valid" / stem / "minimal.json"
        if p.is_file():
            _js(stem, _load(p))
    # V6-37 preview 仍从同一 deck 产出（diff 只是读它）
    deck = _load(ROOT_FIX / "card-decks/deck_76fc3de0f543e77e.json")
    pv = _ok(core, "preview-build", {"artifact": deck})
    assert pv["schema"] == "nf-form-preview/1" and pv["preview_digest"] and pv["export_parity"]["aligned"] is True
    assert pv["preview_digest"] == _load(ROOT_FIX / "previews/cards_from_preview.json")["preview_digest"]
    # V6-34 样例校验 / V6-42 回归报告复核 仍工作
    v = _ok(core, "form-sample-verify", {"id": "sample_longform_cost_brief"})
    assert v["passed"] is True and v["issues"] == []
    rrep = _load(REPO / "app/fixtures/schema/valid/nf-regression-report/minimal.json")
    rv = _ok(core, "regression-report-verify", {"report": rrep})
    assert rv["valid"] is True and rv["current"] is None
    # V6-39 / V6-40 报告夹具仍合法
    ci = _load(REPO / "app/fixtures/change-impact/report.json")
    _js("nf-change-impact", ci)
    rb = _load(REPO / "app/fixtures/schema/valid/nf-rebuild-report/minimal.json")
    _js("nf-rebuild-report", rb)
    # diff 只读命令不修改 fixture root（原目录字节不变）
    root_before = {p.relative_to(ROOT_FIX).as_posix(): _sha(p.read_bytes()) for p in sorted(ROOT_FIX.rglob("*")) if p.is_file()}
    lst = _ok(core, "diff-list", {"root": str(ROOT_FIX)})
    assert lst["count"] == 3
    for r in lst["reports"]:
        _ok(core, "diff-show", {"root": str(ROOT_FIX), "id": r["id"]})
        _ok(core, "diff-verify", {"root": str(ROOT_FIX), "id": r["id"]})
    _ok(core, "diff-build", {"root": str(ROOT_FIX), "from": {"kind": "run", "ref": "runs/po_demo/r1"},
                             "to": {"kind": "run", "ref": "runs/po_demo/r2"}})
    _ok(core, "diff-source", {"root": str(ROOT_FIX), "id": "ad_5383b02660246fbe",
                             "change_id": next(c for c in _load(FIX / "run_report.json")["changes"] if c["state"] == "changed")["id"]})
    _ok(core, "diff-acceptance-list", {"root": str(ROOT_FIX)})
    root_after = {p.relative_to(ROOT_FIX).as_posix(): _sha(p.read_bytes()) for p in sorted(ROOT_FIX.rglob("*")) if p.is_file()}
    assert root_before == root_after, "diff 只读命令不得修改 fixture root"
    # schema 总数与写能力计数（生成物一致性的硬计数在各自测试里另有断言）
    stems = sorted(p.name[: -len(".schema.json")] for p in SCHEMA_DIR.glob("*.schema.json"))
    assert len(stems) == 383
    for s in FIX_SCHEMAS:
        assert s in stems
