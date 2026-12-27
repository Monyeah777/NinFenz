"""V6-41 环境指纹 S1–S5 e2e（真 core + CLI + schema/fixtures + 三面 + Studio 静态；MCP 见 desktop 测试）。

覆盖 14 道：schema/夹具/registry/docs；采集 OS/arch/runtime/core/locale/timezone/fonts[]（排序/上限/可读）；
字段级 diff（same→equal；locale/timezone/fonts 变更明确）；environment_digest 确定性；run-lock 挂载 + 旧锁兼容；
rebuild 报告 environment/classification（identical/environment_only/content_difference/environment_difference/unclassified/blocked）；
可调 locale/timezone 重跑与 align_baseline；快照 save/show/list/幂等/不覆盖/被改；坏/缺/空/权限/隐私 canary；
1000 字体清单性能/截断；CLI/core 同摘要 + Studio 静态/读屏/未跑声明；回归（旧报告/旧锁/V6-38/39 语义）。

运行：python -X utf8 -m pytest app/tests/test_v6_41_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli

SCHEMA_DIR = REPO / "app" / "schema"
AT = "2026-12-17T23:20:00+08:00"
AT2 = "2026-12-17T23:21:00+08:00"
AT3 = "2026-12-17T23:22:00+08:00"


def _schema(name: str) -> dict:
    return json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))


def _js(name: str, doc) -> None:
    errs = sorted(jsonschema.Draft202012Validator(_schema(name)).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} 不合 schema: {[e.message for e in errs]}"


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _cli_ok(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
    assert env["exit"] == 0 and env["ok"] is True, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = run_cli("--json", *args).envelope()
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


def _capture(*extra: str) -> dict:
    return _cli_ok("environment", "capture", *extra)


def _fp_view(fp: dict) -> dict:
    return {k: v for k, v in fp.items() if k != "captured_at"}


def _plan(slots: list[str] | None = None) -> dict:
    slots = slots or ["SLT-01", "SLT-02"]
    steps = [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "m",
              "weight": 100, "inputs": list(slots), "outputs": list(slots), "inputs_digest": "a" * 64}]
    plan = {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": steps,
        "modules": [{"id": "m", "version": "1.0.0"}],
        "assets": [],
        "slots": list(slots),
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
    }
    plan["digest"] = _digest(plan)
    return plan


def _slot_spec(sid: str) -> dict:
    return {"id": sid, "name": sid, "section": "SEC-01", "kind": "text", "required": True,
            "constraints": [], "examples": [], "acceptance": [], "budget": {"max_chars": 4000}}


def _spec(slots: list[str] | None = None) -> dict:
    slots = slots or ["SLT-01", "SLT-02"]
    return {"schema": "nf-md-spec/1", "id": "env-demo-spec", "title": "环境指纹演示", "domain": "demo",
            "version": "1.0.0", "heading_level": 2,
            "sections": [{"id": "SEC-01", "title": "正文", "order": 1, "required": True, "slots": list(slots)}],
            "slots": [_slot_spec(s) for s in slots], "constraints": [], "acceptance": [], "references": []}


BRIEF = "V6-41 环境指纹：同环境同字节，环境不同要能看出。\n第二行：批处理让单位成本下降 32%。\n"
NOTES = "备注：口径说明（inline text 快照）。\n"


def _make_delivery(tmp_path: Path, tag: str = "root", *, oid: str = "po_env-0001", at: str = AT) -> dict:
    """真实 order new --form longform → release → order run（带 --spec/--inputs）。"""
    slots = ["SLT-01", "SLT-02"]
    root = tmp_path / tag
    root.mkdir(parents=True, exist_ok=True)
    brief_b = BRIEF.encode("utf-8")
    notes_b = NOTES.encode("utf-8")
    (root / "brief.txt").write_bytes(brief_b)
    (root / "notes.md").write_bytes(notes_b)
    inputs = [
        {"slot": slots[0], "uri": "brief.txt", "digest": _sha(brief_b), "kind": "file"},
        {"slot": slots[1], "uri": "notes.md", "digest": _sha(notes_b), "kind": "text"},
    ]
    plan = _plan(slots)
    spec_doc = _spec(slots)
    texts = {slots[0]: BRIEF, slots[1]: NOTES}
    patch = {"inputs": inputs, "recipe": {"id": "recipe-demo", "version": "1.0.0", "digest": "b" * 64},
             "parameters": {}, "targets": [{"form": "longform", "format": "md", "profile": "default", "required": True}], "gates": []}
    planp = _write(tmp_path / f"{tag}-plan.json", plan)
    specp = _write(tmp_path / f"{tag}-spec.json", spec_doc)
    inputsp = _write(tmp_path / f"{tag}-inputs.json", texts)
    patchp = _write(tmp_path / f"{tag}-patch.json", patch)
    _cli_ok("order", "new", "--root", str(root), "--id", oid, "--title", f"环境指纹 {tag}", "--from", str(patchp),
            "--form", "longform", "--at", at)
    _cli_ok("order", "release", oid, "--root", str(root), "--at", at)
    run_res = _cli_ok("order", "run", oid, "--root", str(root), "--plan", str(planp), "--spec", str(specp),
                      "--inputs", str(inputsp), "--at", at)
    return {"root": root, "oid": oid, "plan": plan, "spec": spec_doc, "texts": texts, "inputs": inputs,
            "planp": planp, "specp": specp, "inputsp": inputsp, "run": run_res, "run_dir": Path(run_res["run_dir"])}


# ================================================================== Q1 schema / fixtures / registry / docs

def test_q1_schema_fixtures_registry_and_docs():
    for schema in ("nf-environment-fingerprint", "nf-environment-diff", "nf-environment-list", "nf-environment-save"):
        valids = list((REPO / "app/fixtures/schema/valid" / schema).glob("*.json"))
        invalids = list((REPO / "app/fixtures/schema/invalid" / schema).glob("*.json"))
        assert valids and len(invalids) >= 2, schema
        for p in valids:
            _js(schema, _load(p))
        for p in invalids:
            assert list(jsonschema.Draft202012Validator(_schema(schema)).iter_errors(_load(p))), p
    fp = _load(REPO / "app/fixtures/schema/valid/nf-environment-fingerprint/minimal.json")
    _js("nf-environment-fingerprint", fp)
    body = {k: v for k, v in fp.items() if k not in ("environment_digest", "id", "captured_at")}
    assert _digest(body) == fp["environment_digest"] and fp["id"] == "env_" + fp["environment_digest"][:16]
    assert fp["os"]["family"] in ("windows", "linux", "macos", "other") and fp["os"]["version"]
    assert fp["runtime"]["core"] and fp["locale"] and fp["timezone"]
    names = [f["name"].lower() for f in fp["fonts"]]
    assert names == sorted(names) and len(names) == len(set(names))
    assert fp["fonts_info"]["returned"] == len(fp["fonts"])
    diff = _load(REPO / "app/fixtures/schema/valid/nf-environment-diff/minimal.json")
    _js("nf-environment-diff", diff)
    dbody = {k: v for k, v in diff.items() if k not in ("diff_digest", "id")}
    assert _digest(dbody) == diff["diff_digest"] and diff["id"] == "ed_" + diff["diff_digest"][:16]
    assert len(diff["fields"]) == 19 and diff["equal"] is False and diff["summary"]["diff"] >= 2
    assert {"locale", "timezone"} <= {f["field"] for f in diff["fields"] if f["state"] == "diff"}
    save = _load(REPO / "app/fixtures/schema/valid/nf-environment-save/minimal.json")
    _js("nf-environment-save", save)
    assert save["saved"] is True and save["confirm"] is True and save["fingerprint"]["schema"] == "nf-environment-fingerprint/1"

    reg = json.loads((REPO / "app/capability-registry.json").read_text(encoding="utf-8"))
    by = {e["name"]: e for e in reg["entries"]}
    reads = ["environment-capture", "environment-diff", "environment-show", "environment-list", "environment-rebuild"]
    for n in reads:
        e = by[n]
        assert e["side_effect"] == "none" and e["capability"] is None and e["consent_required"] is False
        assert e["annotations"]["readOnlyHint"] is True and e["annotations"]["idempotentHint"] is True
    w = by["environment-save"]
    assert w["side_effect"] == "fs_write" and w["capability"] == "edit" and w["consent_required"] is True
    assert w["annotations"]["readOnlyHint"] is False and w["annotations"]["destructiveHint"] is False
    assert w["examples"] and "output" in w["examples"][0] and not w["examples"][0]["name"].endswith("-input-shape")
    assert w["examples"][0]["name"] == "environment-save-real"
    # capture/diff schema typed and critical fields present
    assert "fonts_limit" in by["environment-capture"]["input_schema"]["properties"]
    assert "old" in by["environment-diff"]["input_schema"]["properties"]
    assert "align_baseline" in by["environment-rebuild"]["input_schema"]["properties"]
    caps = json.loads((REPO / "protocol/capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    assert caps["environment-save"] == "edit" and all(n not in caps for n in reads)
    tools = json.loads((REPO / "app/nf-tools.json").read_text(encoding="utf-8"))
    ops = {o["name"]: o for o in tools["ops"]}
    for n in reads:
        assert ops[n]["side_effect"] == "none" and ops[n]["documented"] is True
    assert ops["environment-save"]["side_effect"] == "fs_write" and ops["environment-save"]["documented"] is True
    mcp = json.loads((REPO / "app/mcp-capability-tools.json").read_text(encoding="utf-8"))
    mt = {t["name"]: t for t in mcp["tools"]}
    for n in reads + ["environment-save"]:
        assert n in mt and mt[n]["annotations"] == by[n]["annotations"]
    cli = (REPO / "app/docs/CLI.md").read_text(encoding="utf-8")
    assert "## 37. `nf environment` 子命令（V6-41 环境指纹" in cli
    for op in reads + ["environment-save"]:
        assert "`" + op + "`" in cli
    for needle in ("NF-ENV-002", "NF-ENV-005", "environment_digest", "environment_difference", "content_difference",
                   "align_baseline", "fonts_info", "China Standard Time", "未跑"):
        assert needle in cli, needle
    contract = (REPO / "app/docs/CONTRACT.md").read_text(encoding="utf-8")
    assert "## 5.51 V6-41 环境指纹" in contract
    for needle in ("environment_digest=sha256", "nf-environment-diff/1", "environment-snapshots/<env_id>.json",
                   "environment_difference", "classification", "NF-ENV-011"):
        assert needle in contract, needle
    for script in ("scripts/nf_tools.py", "scripts/nf_capabilities.py"):
        p = subprocess.run([sys.executable, script, "--check"], cwd=str(REPO), capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, (script, p.stdout[-1200:], p.stderr[-1200:])
    codes = {r["code"] for r in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
    for i in range(1, 12):
        assert ("NF-ENV-%03d" % i) in codes, i


# ================================================================== Q2 capture fields / readable / overrides

def test_q2_capture_fields_readable_and_override():
    fp = _capture("--at", AT, "--fonts-limit", "30")
    _js("nf-environment-fingerprint", fp)
    assert fp["schema"] == "nf-environment-fingerprint/1" and fp["captured_at"] == AT
    assert fp["os"]["family"] in ("windows", "linux", "macos", "other") and isinstance(fp["os"]["version"], str) and fp["os"]["version"]
    assert fp["arch"] and fp["runtime"]["core"] and fp["locale"] and fp["timezone"]
    assert fp["locale_source"] and fp["timezone_source"]
    assert fp["overrides"] == {"locale": None, "timezone": None, "source": "ambient"}
    assert isinstance(fp["environment_digest"], str) and len(fp["environment_digest"]) == 64
    assert fp["environment_digest"] == _digest({k: v for k, v in fp.items() if k not in ("environment_digest", "id", "captured_at")})
    assert fp["id"] == "env_" + fp["environment_digest"][:16]
    fi = fp["fonts_info"]
    assert set(fi) >= {"available", "source", "total", "returned", "limit", "truncated"} and fi["limit"] == 30
    assert fi["returned"] == len(fp["fonts"]) and fi["returned"] <= 30 and fi["total"] >= fi["returned"]
    assert fi["truncated"] == (fi["total"] > fi["returned"])
    names = [f["name"] for f in fp["fonts"]]
    assert [n.lower() for n in names] == sorted(n.lower() for n in names) and len({n.lower() for n in names}) == len(names), names
    if fi["available"]:
        assert all(f.get("source") for f in fp["fonts"])
    else:
        assert fp["fonts"] == [] and fi.get("reason")

    # override locale/timezone → effective fields + overrides + source=flag
    ov = _capture("--at", AT, "--locale", "de-DE", "--timezone", "UTC", "--fonts-limit", "30")
    _js("nf-environment-fingerprint", ov)
    assert ov["locale"] == "de-DE" and ov["timezone"] == "UTC"
    assert ov["locale_source"] == "override:flag" and ov["timezone_source"] == "override:flag"
    assert ov["overrides"] == {"locale": "de-DE", "timezone": "UTC", "source": "flag"}
    assert ov["environment_digest"] != fp["environment_digest"] and ov["id"] != fp["id"]
    # other fields unchanged on same machine
    assert ov["os"] == fp["os"] and ov["arch"] == fp["arch"] and ov["runtime"] == fp["runtime"]
    assert ov["fonts"] == fp["fonts"]

    # show from file / stdin / id roundtrip
    p = _write(Path(_tmp()) / "fp.json", fp) if False else None
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "fp.json"
        _write(p, fp)
        shown = _cli_ok("environment", "show", str(p))
        assert shown == fp
        shown_s = run_cli("--json", "environment", "show", "-", stdin=json.dumps(fp).encode("utf-8")).envelope()["result"]
        assert shown_s == fp

    # human readable output (not only JSON)
    human = run_cli("environment", "capture", "--at", AT, "--fonts-limit", "3")
    assert human.returncode == 0
    for needle in ("environment_digest", "os=", "arch=", "core=", "locale=", "timezone=", "fonts", "overrides"):
        assert needle in human.stdout, (needle, human.stdout[:400])


def _tmp() -> str:
    import tempfile
    return tempfile.gettempdir()


# ================================================================== Q3 digest determinism / tamper

def test_q3_digest_deterministic_and_tamper_rejected():
    a = _capture("--at", AT, "--fonts-limit", "20")
    a_same = _capture("--at", AT, "--fonts-limit", "20")
    assert a == a_same
    b = _capture("--at", AT2, "--fonts-limit", "20")
    assert b["captured_at"] == AT2 and a["captured_at"] == AT
    assert b["environment_digest"] == a["environment_digest"] and b["id"] == a["id"]
    assert _fp_view(a) == _fp_view(b)
    # each override changes digest; same override deterministic
    loc = _capture("--at", AT, "--locale", "de-DE", "--fonts-limit", "20")
    tz = _capture("--at", AT, "--timezone", "UTC", "--fonts-limit", "20")
    both = _capture("--at", AT, "--locale", "de-DE", "--timezone", "UTC", "--fonts-limit", "20")
    digests = {a["environment_digest"], loc["environment_digest"], tz["environment_digest"], both["environment_digest"]}
    assert len(digests) == 4
    assert _capture("--at", AT3, "--locale", "de-DE", "--fonts-limit", "20")["environment_digest"] == loc["environment_digest"]
    # fonts_limit is part of the captured snapshot digest (truncated vs full differ)
    lim = _capture("--at", AT, "--fonts-limit", "5")
    if a["fonts_info"]["total"] > 5:
        assert lim["environment_digest"] != a["environment_digest"] and lim["fonts_info"]["truncated"] is True
    # tamper: change a field but keep digest → core rejects (diff/show/diff-of-saved)
    bad = copy.deepcopy(a)
    bad["locale"] = "de-DE"
    _fail(None, "environment-diff", {"old": bad, "new": a}, "NF-ENV-002") if False else None
    env = _call(_core_bin(), "environment-diff", {"old": bad, "new": a})
    assert env["exit"] != 0 and env["error"]["code"] == "NF-ENV-002"
    env2 = _call(_core_bin(), "environment-show", {"fingerprint": bad})
    assert env2["exit"] != 0 and env2["error"]["code"] == "NF-ENV-002"
    # unsorted fonts / wrong returned rejected
    bad2 = copy.deepcopy(a)
    bad2["fonts"] = list(reversed(bad2["fonts"]))
    bad2["environment_digest"] = _digest({k: v for k, v in bad2.items() if k not in ("environment_digest", "id", "captured_at")})
    bad2["id"] = "env_" + bad2["environment_digest"][:16]
    env3 = _call(_core_bin(), "environment-show", {"fingerprint": bad2})
    assert env3["exit"] != 0 and env3["error"]["code"] == "NF-ENV-002"


def _core_bin() -> Path:
    import os
    v = os.environ.get("NF_APP_CORE")
    if v:
        return Path(v)
    return REPO / "app" / "core" / "target" / "release" / "nf-app-core.exe"


# ================================================================== Q4 field-level diff (locale/timezone/fonts)

def test_q4_diff_fields_locale_timezone_fonts(tmp_path):
    a = _capture("--at", AT, "--fonts-limit", "20")
    same = _cli_ok("environment", "diff", *[str(_write(tmp_path / "a.json", a))] * 2)
    _js("nf-environment-diff", same)
    assert same["equal"] is True and same["summary"]["state"] == "equal" and same["summary"]["diff"] == 0
    assert same["summary"]["total"] == 19 == len(same["fields"]) and same["old_digest"] == same["new_digest"]
    assert all(f["state"] == "equal" and f["old"] == f["new"] for f in same["fields"])
    assert _digest({k: v for k, v in same.items() if k not in ("diff_digest", "id")}) == same["diff_digest"]
    assert same["id"] == "ed_" + same["diff_digest"][:16]
    assert same["diff_digest"] == _cli_ok("environment", "diff", *[str(tmp_path / "a.json")] * 2)["diff_digest"]

    b = _capture("--at", AT2, "--locale", "de-DE", "--timezone", "UTC", "--fonts-limit", "20")
    bp = _write(tmp_path / "b.json", b)
    d = _cli_ok("environment", "diff", str(tmp_path / "a.json"), str(bp))
    _js("nf-environment-diff", d)
    assert d["equal"] is False and d["old_id"] == a["id"] and d["new_id"] == b["id"]
    fld = {f["field"]: f for f in d["fields"]}
    assert fld["locale"] == {"field": "locale", "old": a["locale"], "new": "de-DE", "state": "diff"}
    assert fld["timezone"]["old"] == a["timezone"] and fld["timezone"]["new"] == "UTC" and fld["timezone"]["state"] == "diff"
    assert fld["os.family"]["state"] == "equal" and fld["arch"]["state"] == "equal" and fld["runtime.core"]["state"] == "equal"
    assert fld["overrides.locale"]["old"] is None and fld["overrides.locale"]["new"] == "de-DE"
    assert d["summary"]["effective_changed_fields"] == ["locale", "timezone"]
    assert set(d["summary"]["changed_fields"]) == {"locale", "timezone", "locale_source", "timezone_source",
                                                   "overrides.locale", "overrides.timezone", "overrides.source"}
    assert d["summary"]["diff"] == len(d["summary"]["changed_fields"]) and d["summary"]["equal"] == 19 - d["summary"]["diff"]
    assert d["summary"]["state"] == "diff" and d["fonts"]["added"] == [] and d["fonts"]["removed"] == []

    # fonts 增删改明确（真实字体目录）
    f1 = tmp_path / "fonts1"; f2 = tmp_path / "fonts2"
    f1.mkdir(); f2.mkdir()
    for n in ("Arial.ttf", "b.ttf", "Zed.otf", "readme.txt"):
        (f1 / n).write_bytes(b"x")
    for n in ("Arial.ttf", "b.ttf", "c.ttc", "d.otf", "readme.txt"):
        (f2 / n).write_bytes(b"x")
    fa = _capture("--at", AT, "--fonts-dir", str(f1), "--fonts-limit", "10")
    fb = _capture("--at", AT, "--fonts-dir", str(f2), "--fonts-limit", "10")
    assert [x["name"] for x in fa["fonts"]] == ["Arial.ttf", "b.ttf", "Zed.otf"]  # sorted case-insensitively, txt ignored
    assert fa["fonts_info"]["returned"] == 3 and fa["fonts_info"]["total"] == 3 and fa["fonts_info"]["truncated"] is False
    fd = _cli_ok("environment", "diff", str(_write(tmp_path / "fa.json", fa)), str(_write(tmp_path / "fb.json", fb)))
    _js("nf-environment-diff", fd)
    assert fd["fonts"]["added"] == ["c.ttc", "d.otf"] and fd["fonts"]["removed"] == ["Zed.otf"] and fd["fonts"]["changed"] == []
    assert fd["fonts"]["old_count"] == 3 and fd["fonts"]["new_count"] == 4
    ff = {f["field"]: f for f in fd["fields"]}
    assert ff["fonts.count"]["state"] == "diff" and ff["fonts.total"]["state"] == "diff" and ff["fonts.digest"]["state"] == "diff"
    assert "fonts.digest" in fd["summary"]["effective_changed_fields"]
    assert fa["fonts_info"]["source"] == "custom-fonts" and fa["fonts"][0]["source"] == "custom-fonts"
    # same dir → equal
    fsame = _cli_ok("environment", "diff", str(tmp_path / "fa.json"), str(tmp_path / "fa.json"))
    assert fsame["equal"] is True and fsame["old_digest"] == fa["environment_digest"]
    # fonts limit truncation reflected in fields/counts
    ft = _capture("--at", AT, "--fonts-dir", str(f2), "--fonts-limit", "2")
    assert [x["name"] for x in ft["fonts"]] == ["Arial.ttf", "b.ttf"]
    assert ft["fonts_info"]["truncated"] is True and ft["fonts_info"]["total"] == 4 and ft["fonts_info"]["returned"] == 2
    ftd = _cli_ok("environment", "diff", str(_write(tmp_path / "ft.json", ft)), str(_write(tmp_path / "fb2.json", fb)))
    tfs = {f["field"]: f for f in ftd["fields"]}
    assert tfs["fonts.truncated"]["state"] == "diff" and tfs["fonts.count"]["state"] == "diff"


# ================================================================== Q5 run-lock attach / old lock semantics

def test_q5_run_lock_environment_attach_and_legacy(tmp_path, core):
    d = _make_delivery(tmp_path)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    lock = _load(run_dir / "lock.json")
    runj = _load(run_dir / "run.json")
    env = lock.get("environment")
    assert isinstance(env, dict), "order run 的 run-lock 应挂 environment (V6-41)"
    _js("nf-environment-fingerprint", env)
    assert env["captured_at"] == AT and env["overrides"]["source"] == "ambient"
    # same as current capture at same at (same machine)
    cur = _capture("--at", AT)
    assert env["environment_digest"] == cur["environment_digest"] and env["id"] == cur["id"]
    assert env["locale"] == cur["locale"] and env["timezone"] == cur["timezone"] and env["fonts"] == cur["fonts"]
    assert env == cur, "order run 记录的 environment 应与同时刻 capture 一致"
    # lock_digest 覆盖 environment（去掉 lock_digest/created_at 的 canonical sha256 同值）
    body = {k: v for k, v in lock.items() if k not in ("lock_digest", "created_at")}
    assert _digest(body) == lock["lock_digest"]
    assert runj["lock_digest"] == lock["lock_digest"]
    assert runj["input_lock_digest"] == lock["input_lock_digest"]  # V6-38 未破
    rv = _ok(core, "run-lock-verify", {"lock": lock})
    assert rv["ok"] is True and rv["lock_digest"] == lock["lock_digest"]
    # show --run / show <run_dir> / list
    shown = _cli_ok("environment", "show", "--run", str(run_dir), "--root", str(root))
    assert shown == env
    shown2 = _cli_ok("environment", "show", str(run_dir))
    assert shown2 == env
    lst = _cli_ok("environment", "list", "--root", str(root))
    _js("nf-environment-list", lst)
    runs = [r for r in lst["runs"] if r["has_environment"]]
    assert len(runs) == 1 and runs[0]["environment_id"] == env["id"] and runs[0]["environment_digest"] == env["environment_digest"]
    assert runs[0]["valid"] is True and runs[0]["order_id"] == oid and runs[0]["locale"] == env["locale"]

    # tamper lock.environment → run-lock-verify fails (NF-ENV-002); rebuild verify blocked (NF-RB-008)
    orig_lock_bytes = (run_dir / "lock.json").read_bytes()
    tl = copy.deepcopy(lock)
    tl["environment"]["locale"] = "de-DE"
    _write(run_dir / "lock.json", tl)
    bad = _ok(core, "run-lock-verify", {"lock": tl})
    assert bad["ok"] is False and any(i["code"] == "NF-LOCK-001" and "environment" in i["message"] and "NF-ENV-002" in i["message"] for i in bad["issues"])
    env_bad = run_cli("--json", "rebuild", "verify", oid, "--root", str(root), "--at", AT).envelope()
    assert env_bad["exit"] == 1 and env_bad["error"]["code"] == "NF-RB-008", env_bad.get("error")
    assert "NF-ENV-002" in json.dumps(env_bad["result"]["blockers"], ensure_ascii=False)
    (run_dir / "lock.json").write_bytes(orig_lock_bytes)

    # old lock (remove environment, reseal, update references) → old semantics still OK; report baseline null/unclassified
    old = copy.deepcopy(lock)
    old.pop("environment")
    old.pop("lock_digest")
    old["lock_digest"] = _digest({k: v for k, v in old.items() if k not in ("lock_digest", "created_at")})
    (run_dir / "lock.json").write_bytes(_canon(old))
    rj = _load(run_dir / "run.json"); rj["lock_digest"] = old["lock_digest"]; (run_dir / "run.json").write_bytes(_canon(rj))
    order = _load(root / "orders" / f"{oid}.json")
    order["runs"][-1]["lock_digest"] = old["lock_digest"]
    (root / "orders" / f"{oid}.json").write_bytes(_canon(order))
    assert _ok(core, "run-lock-verify", {"lock": old})["ok"] is True
    rep = _cli_ok("rebuild", "verify", oid, "--root", str(root), "--at", AT)
    assert rep["verdict"] == "identical" and rep["classification"] == "identical"
    assert rep["environment"]["baseline"] is None and rep["environment"]["rebuild"]["id"] == env["id"]
    assert rep["environment"]["comparison"] == "unknown" and rep["environment"]["diff"] is None
    # align_baseline unavailable on old run → NF-ENV-010
    e = _cli_err("environment", "rebuild", oid, "--root", str(root), "--align-baseline", "--at", AT)
    assert e["error"]["code"] == "NF-ENV-010"
    # old run content differs → unclassified (not content_difference)
    rp = run_dir / "result.md"; orig = rp.read_bytes(); rp.write_bytes(orig + b"\nlegacy diff\n")
    e = run_cli("--json", "environment", "rebuild", oid, "--root", str(root), "--at", AT).envelope()
    assert e["exit"] == 0 and e["result"]["verdict"] == "different"
    assert e["result"]["classification"] == "unclassified"
    assert e["result"]["environment"]["comparison"] == "unknown" and e["result"]["environment"]["baseline"] is None
    rp.write_bytes(orig)
    # list shows old run has_environment=false (不冒充)
    lst2 = _cli_ok("environment", "list", "--root", str(root))
    assert any((not r["has_environment"]) and r["valid"] for r in lst2["runs"] if r["run_dir"].endswith("r1-01"))


# ================================================================== Q6 environment rebuild / classification matrix

def test_q6_environment_rebuild_classification_matrix(tmp_path):
    d = _make_delivery(tmp_path)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    base = _load(run_dir / "lock.json")["environment"]
    base_view = _fp_view(base)
    rep = _cli_ok("rebuild", "verify", oid, "--root", str(root), "--at", AT)
    _js("nf-rebuild-report", rep)
    env = rep["environment"]
    assert rep["classification"] == "identical" and env["comparison"] == "same"
    assert env["baseline"] == base_view and env["rebuild"] == base_view and "captured_at" not in env["baseline"]
    assert env["diff"]["equal"] is True and env["effective_changed_fields"] == [] and env["reason"]
    assert rep["verdict"] == "identical" and rep["report_digest"] == _digest({k: v for k, v in rep.items() if k not in ("report_digest", "created_at", "id")})
    # old report without env stays valid & verifies
    old_rep = _load(REPO / "app/fixtures/schema/valid/nf-rebuild-report/minimal.json")
    vold = _cli_ok("rebuild", "verify-report", str(_write(tmp_path / "old-rep.json", old_rep)))
    assert vold["ok"] is True and "environment" not in old_rep

    # explicit override → content identical, env different → environment_only
    r2 = _cli_ok("environment", "rebuild", oid, "--root", str(root), "--locale", "de-DE", "--timezone", "UTC", "--at", AT)
    _js("nf-rebuild-report", r2)
    assert r2["verdict"] == "identical" and r2["classification"] == "environment_only"
    e2 = r2["environment"]
    assert e2["comparison"] == "different" and e2["effective_changed_fields"] == ["locale", "timezone"]
    assert e2["baseline"] == base_view  # baseline unchanged
    assert e2["rebuild"]["locale"] == "de-DE" and e2["rebuild"]["timezone"] == "UTC"
    assert e2["rebuild"]["overrides"] == {"locale": "de-DE", "timezone": "UTC", "source": "flag"}
    assert e2["rebuild"]["environment_digest"] != base_view["environment_digest"]
    assert e2["diff"]["equal"] is False and e2["diff"]["old_id"] == base["id"]
    diff_fields = {f["field"]: f for f in e2["diff"]["fields"] if f["state"] == "diff"}
    assert diff_fields["locale"]["old"] == base["locale"] and diff_fields["locale"]["new"] == "de-DE"
    assert diff_fields["timezone"]["old"] == base["timezone"] and diff_fields["timezone"]["new"] == "UTC"
    # report digest covers environment/classification; different at same env same digest
    r2b = _cli_ok("environment", "rebuild", oid, "--root", str(root), "--locale", "de-DE", "--timezone", "UTC", "--at", AT2)
    assert r2b["report_digest"] == r2["report_digest"] and r2b["id"] == r2["id"] and r2b["created_at"] == AT2
    # core rebuild-verify accepts overrides too
    raw = _ok(_core_bin(), "rebuild-verify", {"root": str(root), "order_id": oid, "locale": "de-DE", "timezone": "UTC", "at": AT})
    assert raw == r2

    # align_baseline: overrides still declared but effective env same → identical
    r3 = _cli_ok("environment", "rebuild", oid, "--root", str(root), "--align-baseline", "--at", AT)
    e3 = r3["environment"]
    assert r3["classification"] == "identical" and e3["comparison"] == "same" and e3["effective_changed_fields"] == []
    assert e3["rebuild"]["locale"] == base["locale"] and e3["rebuild"]["timezone"] == base["timezone"]
    assert e3["rebuild"]["overrides"] == {"locale": base["locale"], "timezone": base["timezone"], "source": "flag"}
    assert e3["diff"]["equal"] is False and e3["diff"]["summary"]["effective_changed_fields"] == []
    assert set(e3["diff"]["summary"]["changed_fields"]) == {"locale_source", "timezone_source", "overrides.locale", "overrides.timezone", "overrides.source"}

    # content tampered: ambient → content_difference; override env diff → environment_difference; align → content_difference
    rp = run_dir / "result.md"; orig = rp.read_bytes(); rp.write_bytes(orig + b"\ntampered for classification\n")
    c1 = run_cli("--json", "environment", "rebuild", oid, "--root", str(root), "--at", AT).envelope()
    assert c1["exit"] == 0 and c1["ok"] and c1["result"]["verdict"] == "different"
    assert c1["result"]["classification"] == "content_difference" and c1["result"]["environment"]["comparison"] == "same"
    assert any(e["key"] == "output:result.md" and e["state"] == "different" for e in c1["result"]["entries"])
    c2 = run_cli("--json", "environment", "rebuild", oid, "--root", str(root), "--locale", "de-DE", "--at", AT).envelope()
    assert c2["exit"] == 0 and c2["ok"] and c2["result"]["classification"] == "environment_difference"
    assert c2["result"]["verdict"] == "different" and c2["result"]["environment"]["effective_changed_fields"] == ["locale"]
    c3 = run_cli("--json", "environment", "rebuild", oid, "--root", str(root), "--align-baseline", "--at", AT).envelope()
    assert c3["exit"] == 0 and c3["result"]["classification"] == "content_difference"
    assert c3["result"]["environment"]["comparison"] == "same" and c3["result"]["environment"]["effective_changed_fields"] == []
    # rebuild verify (gate semantics unchanged): different → NF-RB-030 with report carrying classification
    gate = run_cli("--json", "rebuild", "verify", oid, "--root", str(root), "--at", AT).envelope()
    assert gate["exit"] == 1 and gate["error"]["code"] == "NF-RB-030"
    assert gate["result"]["classification"] == "content_difference"
    rp.write_bytes(orig)

    # save via environment rebuild → report with env saved & verify-report ok; tamper env → rejected
    sv = _cli_ok("environment", "rebuild", oid, "--root", str(root), "--locale", "de-DE", "--at", AT, "--save", "--confirm", "--reason", "环境重跑存证")
    saved_rep = sv["report"]
    assert sv["saved"]["saved"] is True and saved_rep["classification"] == "environment_only"
    assert (root / sv["saved"]["path"]).is_file()
    vr = _cli_ok("rebuild", "verify-report", saved_rep["id"], "--root", str(root))
    assert vr["ok"] is True and vr["evidence_checked"] is True
    forged = copy.deepcopy(saved_rep)
    forged["environment"]["rebuild"]["locale"] = "fr-FR"
    (root / "rebuild-reports" / f"{saved_rep['id']}.json").write_text(json.dumps(forged, ensure_ascii=False), encoding="utf-8")
    e_bad = _cli_err("rebuild", "show", saved_rep["id"], "--root", str(root))
    assert e_bad["error"]["code"] in ("NF-RB-018", "NF-RB-019")
    # re-digest the forged report so only semantic env checks can catch it → NF-RB-019
    forged.pop("report_digest"); forged.pop("id")
    forged["report_digest"] = _digest(forged)
    forged["id"] = "rb_" + forged["report_digest"][:16]
    vforged = _ok(_core_bin(), "rebuild-report-verify", {"report": forged})
    assert vforged["ok"] is False and any(i["code"] == "NF-RB-019" for i in vforged["issues"]), vforged["issues"]
    # environment override invalid
    e9 = _cli_err("environment", "rebuild", oid, "--root", str(root), "--timezone", "UTC;rm", "--at", AT)
    assert e9["error"]["code"] == "NF-ENV-009"


# ================================================================== Q7 snapshot save/show/list

def test_q7_snapshot_save_show_list_and_conflicts(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    fp = _capture("--at", AT, "--fonts-limit", "12")
    # missing confirm → NF-ENV-005 exit 3 zero write
    e = _cli_err("environment", "capture", "--at", AT, "--fonts-limit", "12", "--save", "--root", str(root), "--reason", "x")
    assert e["error"]["code"] == "NF-ENV-005" and e["exit"] == 3
    assert not (root / "environment-snapshots").exists()
    # empty reason → NF-ENV-006 exit 3 zero write
    e = _cli_err("environment", "capture", "--at", AT, "--fonts-limit", "12", "--save", "--confirm", "--root", str(root), "--reason", "  ")
    assert e["error"]["code"] == "NF-ENV-006" and e["exit"] == 3
    assert not (root / "environment-snapshots").exists()
    # good save
    res = _cli_ok("environment", "capture", "--at", AT, "--fonts-limit", "12", "--save", "--confirm", "--root", str(root), "--reason", "保存基线环境", "--by", "tester")
    assert res["fingerprint"] == fp
    saved = res["saved"]; _js("nf-environment-save", saved)
    assert saved["saved"] is True and saved["already"] is False and saved["env_id"] == fp["id"]
    assert saved["environment_digest"] == fp["environment_digest"] and saved["confirm"] is True and saved["by"] == "tester" and saved["reason"] == "保存基线环境"
    assert saved["path"] == f"environment-snapshots/{fp['id']}.json"
    sp = root / saved["path"]
    assert sp.is_file() and _load(sp) == fp
    # idempotent: same env digest (different captured_at) → already=true, original captured_at kept
    again = _cli_ok("environment", "capture", "--at", AT2, "--fonts-limit", "12", "--save", "--confirm", "--root", str(root), "--reason", "again")
    assert again["saved"]["already"] is True and again["saved"]["captured_at"] == AT
    assert _load(sp) == fp
    # save via explicit file / id
    fp2 = _capture("--at", AT, "--locale", "de-DE", "--timezone", "UTC", "--fonts-limit", "12")
    fp2p = _write(tmp_path / "fp2.json", fp2)
    s2 = _cli_ok("environment", "save", str(fp2p), "--root", str(root), "--confirm", "--reason", "第二个环境")
    assert s2["already"] is False and (root / s2["path"]).is_file()
    s2b = _cli_ok("environment", "save", fp2["id"], "--root", str(root), "--confirm", "--reason", "再来")
    assert s2b["already"] is True
    # show / list
    assert _cli_ok("environment", "show", fp["id"], "--root", str(root)) == fp
    assert _cli_ok("environment", "show", fp2["id"], "--root", str(root)) == fp2
    lst = _cli_ok("environment", "list", "--root", str(root))
    _js("nf-environment-list", lst)
    assert lst["count"] == 2 and {s["id"] for s in lst["snapshots"]} == {fp["id"], fp2["id"]}
    assert all(s["valid"] for s in lst["snapshots"]) and all(s["issues_count"] == 0 for s in lst["snapshots"])
    # missing / bad ids
    assert _cli_err("environment", "show", "env_0000000000000000", "--root", str(root))["error"]["code"] == "NF-ENV-003"
    assert _cli_err("environment", "show", "../etc/passwd", "--root", str(root))["error"]["code"] == "NF-ENV-001"
    # tamper saved snapshot → show rejects NF-ENV-002; list valid=false; diff by id fails
    tam = _load(sp); tam["locale"] = "fr-FR"; _write(sp, tam)
    e_t = _cli_err("environment", "show", fp["id"], "--root", str(root))
    assert e_t["error"]["code"] == "NF-ENV-002"
    l2 = _cli_ok("environment", "list", "--root", str(root))
    row = next(s for s in l2["snapshots"] if s["id"] == fp["id"])
    assert row["valid"] is False and row["issues_count"] >= 1
    e_d = _cli_err("environment", "diff", fp["id"], fp2["id"], "--root", str(root))
    assert e_d["error"]["code"] == "NF-ENV-002"
    # same id but corrupt existing → NF-ENV-007 (no overwrite)
    e7 = _cli_err("environment", "capture", "--at", AT, "--fonts-limit", "12", "--save", "--confirm", "--root", str(root), "--reason", "conflict")
    assert e7["error"]["code"] == "NF-ENV-007"
    assert _load(sp) == tam  # unchanged
    # bad filenames / unparseable files are reported as invalid, not skipped
    (root / "environment-snapshots" / "bad-name.json").write_text("{}", encoding="utf-8")
    (root / "environment-snapshots" / "env_0123456789abcdef.json").write_text("{not json", encoding="utf-8")
    l3 = _cli_ok("environment", "list", "--root", str(root))
    assert len(l3["invalid"]) == 2 and all(i["code"] == "NF-ENV-004" for i in l3["invalid"])
    # save tampered fingerprint → NF-ENV-002 zero new write
    before = sorted(p.name for p in (root / "environment-snapshots").iterdir())
    badfp = _capture("--at", AT, "--timezone", "UTC", "--fonts-limit", "12"); badfp["locale"] = "xx-YY"
    e2 = _cli_err("environment", "save", str(_write(tmp_path / "badfp.json", badfp)), "--root", str(root), "--confirm", "--reason", "bad")
    assert e2["error"]["code"] == "NF-ENV-002"
    assert sorted(p.name for p in (root / "environment-snapshots").iterdir()) == before


# ================================================================== Q8 bad / empty / unavailable / privacy

def test_q8_bad_empty_unavailable_and_privacy_canary(tmp_path, core):
    # unavailable fonts dir → explicit available=false (not fake empty)
    miss = tmp_path / "no-such-fonts"
    fp = _capture("--at", AT, "--fonts-dir", str(miss))
    _js("nf-environment-fingerprint", fp)
    assert fp["fonts"] == [] and fp["fonts_info"]["available"] is False
    assert fp["fonts_info"]["returned"] == 0 and fp["fonts_info"]["total"] == 0 and fp["fonts_info"]["truncated"] is False
    assert fp["fonts_info"]["reason"]
    # empty existing dir → available true, total 0 (explicit empty ≠ unavailable)
    empty = tmp_path / "empty-fonts"; empty.mkdir()
    ep = _capture("--at", AT, "--fonts-dir", str(empty))
    _js("nf-environment-fingerprint", ep)
    assert ep["fonts"] == [] and ep["fonts_info"]["available"] is True and ep["fonts_info"]["total"] == 0 and ep["fonts_info"]["truncated"] is False
    dd = _cli_ok("environment", "diff", str(_write(tmp_path / "fp-miss.json", fp)), str(_write(tmp_path / "fp-empty.json", ep)))
    fld = {f["field"]: f for f in dd["fields"]}
    assert fld["fonts.available"]["state"] == "diff" and fld["fonts.available"]["old"] is False and fld["fonts.available"]["new"] is True
    assert fld["fonts.reason"]["state"] == "diff"

    # invalid inputs (core + CLI)
    _fail(core, "environment-capture", {"locale": "de-DE\u0001"}, "NF-ENV-009")
    _fail(core, "environment-capture", {"timezone": "UTC;rm"}, "NF-ENV-009")
    _fail(core, "environment-capture", {"fonts_limit": 0}, "NF-ENV-001")
    _fail(core, "environment-capture", {"fonts_limit": 2001}, "NF-ENV-001")
    _fail(core, "environment-capture", {"fonts_limit": "5"}, "NF-ENV-001")
    _fail(core, "environment-capture", {"at": "not-a-time"}, "NF-ENV-001")
    _fail(core, "environment-capture", {"locale": 5}, "NF-ENV-001")
    _fail(core, "environment-diff", {"old": fp}, "NF-ENV-001")
    _fail(core, "environment-diff", {"old": {"schema": "x"}, "new": ep}, "NF-ENV-002")
    _fail(core, "environment-show", {"id": "env_zzzzzzzzzzzzzzzz", "root": str(tmp_path)}, "NF-ENV-001")
    _fail(core, "environment-show", {"path": str(tmp_path / "nope.json")}, "NF-ENV-004")
    _fail(core, "environment-save", {"root": str(tmp_path), "fingerprint": fp, "confirm": True, "reason": ""}, "NF-ENV-006")
    e = _cli_err("environment", "capture", "--fonts-limit", "0")
    assert e["error"]["code"] == "NF-ENV-001"

    # secrets: canary env var value must NOT appear; locale env is read (normalized) with source env:LC_ALL
    canary = "sk-V641-CANARY-9f3a2b7c"
    c = run_cli("--json", "environment", "capture", "--at", AT, "--fonts-limit", "5",
                env={"NF_V641_SECRET_TOKEN": canary, "LC_ALL": "de_DE.UTF-8", "TZ": "UTC"})
    env = c.envelope()
    assert env["ok"] is True
    raw = c.stdout
    assert canary not in raw and "NF_V641_SECRET_TOKEN" not in raw and "secret" not in raw.lower()
    r = env["result"]
    assert r["locale"] == "de-DE" and r["locale_source"] == "env:LC_ALL"
    assert r["timezone"] == "UTC" and r["timezone_source"] == "env:TZ"
    assert r["overrides"]["source"] == "ambient"
    # also no full environment dump: schema has no arbitrary env dict
    assert "env" not in r


# ================================================================== Q9 perf: 1000 fonts list bounded/sorted

def test_q9_fonts_1000_perf_sorted_truncated(tmp_path):
    fd = tmp_path / "fonts1000"; fd.mkdir()
    for i in range(1000):
        (fd / f"font_{i:04d}.ttf").write_bytes(b"x")
    (fd / "notes.txt").write_bytes(b"x")
    (fd / "Font_0001.TTF").write_bytes(b"x")  # case-duplicate of font_0001.ttf on case-insensitive FS or distinct name
    t0 = time.perf_counter()
    fp = _capture("--at", AT, "--fonts-dir", str(fd))
    dt = time.perf_counter() - t0
    assert dt < 5.0, f"capture 1000 fonts took {dt:.2f}s"
    fi = fp["fonts_info"]
    assert fi["limit"] == 500 and fi["returned"] == 500 and fi["truncated"] is True
    assert fi["total"] in (1000, 1001) and fi["total"] > 500
    names = [f["name"].lower() for f in fp["fonts"]]
    assert names == sorted(names) and len(names) == len(set(names)) == 500
    assert names[0] == "font_0000.ttf"
    # raised limit → all returned, not truncated
    fp2 = _capture("--at", AT, "--fonts-dir", str(fd), "--fonts-limit", "2000")
    _js("nf-environment-fingerprint", fp2)
    assert fp2["fonts_info"]["returned"] == fp2["fonts_info"]["total"] >= 1000
    assert fp2["fonts_info"]["truncated"] is False and fp2["environment_digest"] != fp["environment_digest"]
    fp3 = _capture("--at", AT, "--fonts-dir", str(fd), "--fonts-limit", "1")
    assert fp3["fonts_info"]["returned"] == 1 and fp3["fonts_info"]["truncated"] is True and len(fp3["fonts"]) == 1


# ================================================================== Q10 three surfaces same digest + Studio static

def test_q10_three_surfaces_same_digest_and_studio_static(core):
    req = {"at": AT, "fonts_limit": 15}
    raw = _ok(core, "environment-capture", req)
    cli = _capture("--at", AT, "--fonts-limit", "15")
    assert raw == cli and raw["environment_digest"] == cli["environment_digest"] and raw["id"] == cli["id"]
    d2 = _capture("--at", AT, "--locale", "de-DE", "--fonts-limit", "15")
    raw_d = _ok(core, "environment-diff", {"old": raw, "new": d2})
    cli_d = _cli_ok("environment", "diff", *[str(_write(Path(_tmp()) / f"v641-{n}.json", x)) for n, x in (("a", raw), ("b", d2))])
    assert raw_d["diff_digest"] == cli_d["diff_digest"] and raw_d["summary"] == cli_d["summary"]
    # MCP 三面同摘要见 desktop/tests/test_mcp_ops.py::TestEnvironmentMcp（stdlib unittest）
    mcp_test = (REPO / "desktop/tests/test_mcp_ops.py").read_text(encoding="utf-8")
    assert "class TestEnvironmentMcp" in mcp_test and "environment-capture" in mcp_test and "environment-save" in mcp_test

    # Studio 静态面：EnvironmentService / EnvironmentPage / 导航 / 服务注册
    win = REPO / "app" / "windows" / "src"
    svc = (win / "NFStudio.App.Core" / "EnvironmentService.cs").read_text(encoding="utf-8")
    for op in ("environment-capture", "environment-diff", "environment-show", "environment-list", "environment-save", "environment-rebuild"):
        assert op in svc, op
    assert "class EnvironmentService" in svc and "confirm" in svc and "reason" in svc
    xaml = (win / "NFStudio.App" / "Pages" / "EnvironmentPage.xaml").read_text(encoding="utf-8")
    cs = (win / "NFStudio.App" / "Pages" / "EnvironmentPage.xaml.cs").read_text(encoding="utf-8")
    # P1-4/UX P0-1：环境证据文案在 Domain/Environment 的 CoreUxText key 指向 zh-CN resw；读屏长文移除后锚点读真实资源。
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(win / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    ux_ref = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\("([^"]+)"')
    env_text = (win / "NFStudio.App.Core" / "Domain" / "Environment" / "EnvironmentText.cs").read_text(encoding="utf-8")
    copy = "\n".join(zh.get(k, "") for k in ux_ref.findall(cs + "\n" + env_text))
    for needle in ("AutomationProperties.Name", "AutomationProperties.LiveSetting", "AccessKey", "TabIndex", "Foreground",
                   "environment_digest", "environment-snapshots", "[DIFF]", "[EQUAL]", "[ADDED]", "[REMOVED]",
                   "[CHANGED]", "environment_difference", "content_difference", "environment_only", "unclassified", "blocked",
                   "fonts", "覆盖", "确认", "未跑", "屏幕阅读器"):
        assert needle in xaml or needle in cs or needle in copy, needle
    for needle in ("AppServices.Environments.Capture", "AppServices.Environments.Diff", "AppServices.Environments.Rebuild",
                   "AppServices.Environments.Save", "AppServices.Environments.List", "AppServices.Environments.Show",
                   "VirtualKey.Escape", "VirtualKey.Enter", "NF-ENV-005", "NF-ENV-006", "environment_difference", "content_difference"):
        assert needle in cs or needle in copy, needle
    appsvc = "\n".join((win / "NFStudio.App" / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    assert "EnvironmentService? Environments" in appsvc and "new EnvironmentService(_client, home)" in appsvc and "_next.Environments = new EnvironmentService(_client, home);" in appsvc
    mwx = (win / "NFStudio.App" / "MainWindow.xaml").read_text(encoding="utf-8")
    mwcs = (win / "NFStudio.App" / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert 'x:Name="EnvironmentNav"' in mwx and "OnEnvironment" in mwx
    assert "OnEnvironment" in mwcs and "typeof(EnvironmentPage)" in mwcs


# ================================================================== Q11 regression: V6-38/39 semantics + old fixtures

def test_q11_regressions_old_locks_reports_and_v638(tmp_path, core):
    d = _make_delivery(tmp_path)
    root, oid, run_dir = d["root"], d["oid"], d["run_dir"]
    # V6-38 input lock remains enforced on new delivery runs
    brief = root / "brief.txt"; bb = brief.read_bytes(); brief.write_bytes(b"changed after release\n")
    before_dirs = sorted(p.name for p in (root / "runs" / oid).iterdir())
    e = _cli_err("order", "run", oid, "--root", str(root), "--plan", str(d["planp"]), "--at", AT2)
    assert e["error"]["code"] == "NF-FPR-007"
    assert sorted(p.name for p in (root / "runs" / oid).iterdir()) == before_dirs
    brief.write_bytes(bb)
    assert (run_dir / "input-lock.json").is_file()
    # rebuild verify identical still identical with env present; repeat deterministic
    r1 = _cli_ok("rebuild", "verify", oid, "--root", str(root), "--at", AT)
    r2 = _cli_ok("rebuild", "verify", oid, "--root", str(root), "--at", AT)
    assert r1 == r2 and r1["verdict"] == "identical" and r1["blockers"] == []
    # old lock fixture (no environment) still schema-valid; new env fields optional
    old_lock_schema = _schema("nf-run-lock")
    for p in (REPO / "app/fixtures/schema/valid/nf-run-lock").glob("*.json"):
        doc = _load(p)
        assert list(jsonschema.Draft202012Validator(old_lock_schema).iter_errors(doc)) == [], p
        assert "environment" not in doc
    # old report fixture still accepted by verify-report (no env requirement)
    old_rep = _load(REPO / "app/fixtures/schema/valid/nf-rebuild-report/minimal.json")
    assert "classification" not in old_rep and "environment" not in old_rep
    assert _ok(core, "rebuild-report-verify", {"report": old_rep})["ok"] is True
    # input lock diff/verify still fine on the delivery
    lic = _cli_ok("input-lock", "verify", str(run_dir), "--root", str(root), "--inputs", str(d["inputsp"]))
    assert lic["ok"] is True and lic["content_checked"] is True
    # environment list includes both snapshot/runs views only when asked root; does not write
    before = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    _cli_ok("environment", "capture", "--at", AT, "--fonts-limit", "5")
    _cli_ok("environment", "list", "--root", str(root))
    _cli_ok("environment", "show", "--run", str(run_dir), "--root", str(root))
    _cli_ok("environment", "rebuild", oid, "--root", str(root), "--locale", "de-DE", "--at", AT)
    after = {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
    assert before == after, "只读环境 op 不得改数据根字节"
