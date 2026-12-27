"""V7-41 一次性多形导出（one-shot multiform export）e2e（14 道）。

S1 closed schema/manifest/fixtures/errors/docs；S2 同一真实源一次导出 long|card|qa × md|json|html
到受控目录、一份 manifest 列全部产出（bytes/sha256/output_digest 齐、源只读不变）；
S3 部分失败隔离（unsupported_format / output_path_blocked / missing_form_content）诚实 partial|failed；
S4 retry --failed-only --confirm 仅重试 failed、成功文件/bytes/sha256/attempt 原样不动、history 追加；
S5 tamper/stale/verify/show/list、纯 Python CLI、性能/回归/LF hygiene、MCP/Studio 如实未做。
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import CLI_DIR, REPO, SCHEMA_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import multiform_export as mfx  # noqa: E402
from nf_app.canonical import canonical_bytes, digest, sha256_hex  # noqa: E402
import perf_gate

FX = REPO / "app" / "fixtures" / "multiform_export"
SCHEMA_ROOT = SCHEMA_DIR / "multiform_export"
SOURCE = FX / "source.json"
TARGETS_ALL = FX / "targets_all.json"
TARGETS_PARTIAL = FX / "targets_partial.json"
CLI_DOC = REPO / "app" / "docs" / "CLI.md"
PLAN_DOC = REPO / ".nf-logs" / "plans" / "2026-12-15_V7-41_ONE_SHOT_MULTIFORM_EXPORT_TOP_BENCHMARK.md"
EXAMPLES = json.loads((FX / "examples.json").read_text(encoding="utf-8"))
AT = "2026-12-19T12:00:00Z"
AT2 = "2026-12-19T12:10:00Z"
AT3 = "2026-12-19T12:20:00Z"
SCHEMA_FILES = [
    "nf-multiform-export.schema.json", "nf-multiform-export-source.schema.json",
    "nf-multiform-export-request.schema.json", "nf-multiform-export-run-result.schema.json",
    "nf-multiform-export-retry-result.schema.json", "nf-multiform-export-show.schema.json",
    "nf-multiform-export-list.schema.json", "nf-multiform-export-verify.schema.json",
]
SCHEMA_FOR = {
    "manifest": "nf-multiform-export.schema.json",
    "source": "nf-multiform-export-source.schema.json",
    "request": "nf-multiform-export-request.schema.json",
    "run-result": "nf-multiform-export-run-result.schema.json",
    "retry-result": "nf-multiform-export-retry-result.schema.json",
    "show": "nf-multiform-export-show.schema.json",
    "list": "nf-multiform-export-list.schema.json",
    "verify": "nf-multiform-export-verify.schema.json",
}
ALL_CODES = {c["code"]: c for c in json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))["codes"]}
VALIDATORS: dict[str, Draft202012Validator] = {}


# --------------------------------------------------------------------------- helpers
def _v(name: str) -> Draft202012Validator:
    if name not in VALIDATORS:
        schema = json.loads((SCHEMA_ROOT / SCHEMA_FOR[name]).read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        VALIDATORS[name] = Draft202012Validator(schema)
    return VALIDATORS[name]


def _validate(name: str, obj) -> None:
    errs = sorted(_v(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    assert not errs, (name, [str(e.message) for e in errs][:5])


def _load_json(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _targets(which: str = "all") -> list[dict]:
    return _load_json(TARGETS_ALL if which == "all" else TARGETS_PARTIAL)["targets"]


def _write_json(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return path


def _write_request(path: Path, targets: list[dict], **extra) -> Path:
    obj = {"schema": "nf-multiform-export-request/1", "targets": targets}
    obj.update(extra)
    return _write_json(path, obj)


def _copy_source(root: Path) -> Path:
    (root / "sources").mkdir(parents=True, exist_ok=True)
    dst = root / "sources" / "src_launch.json"
    shutil.copyfile(SOURCE, dst)
    return dst


def _run(root: Path, targets: Path = TARGETS_ALL, source: Path | None = None, at: str = AT, extra=()):
    src = Path(source) if source else root / "sources" / "src_launch.json"
    r = run_cli("--json", "multiform-export", "run", "--root", str(root), "--source", str(src),
                "--targets", str(targets), "--at", at, *extra)
    return r, r.json()


def _retry(root: Path, manifest, at: str = AT2, flags=("--failed-only", "--confirm")):
    r = run_cli("--json", "multiform-export", "retry", str(manifest), "--root", str(root), *flags, "--at", at)
    return r, r.json()


def _verify(root: Path | None, manifest=None):
    args = ["--json", "multiform-export", "verify"]
    if manifest is not None:
        args.append(str(manifest))
    if root is not None:
        args += ["--root", str(root)]
    r = run_cli(*args)
    return r, r.json()


def _show(root: Path | None, manifest):
    args = ["--json", "multiform-export", "show", str(manifest)]
    if root is not None:
        args += ["--root", str(root)]
    r = run_cli(*args)
    return r, r.json()


def _list(root: Path):
    r = run_cli("--json", "multiform-export", "list", "--root", str(root))
    return r, r.json()


def _mpath(root: Path, eid: str) -> Path:
    return root / "multiform-exports" / "manifests" / (eid + ".json")


def _stored(root: Path, eid: str) -> dict:
    return _load_json(_mpath(root, eid))


def _seal(m: dict) -> dict:
    m["manifest_digest"] = digest({k: v for k, v in m.items() if k != "manifest_digest"})
    return m


def _seal_field(doc: dict, field: str) -> dict:
    doc[field] = digest({k: v for k, v in doc.items() if k != field})
    return doc


def _eid_for(source_path: Path, targets: list[dict], order_id: str | None = None) -> str:
    raw = Path(source_path).read_bytes()
    s = json.loads(raw.decode("utf-8"))
    return mfx.expected_export_id(s["id"], sha256_hex(raw), order_id, targets)


def _snapshot(root: Path, m: dict) -> dict:
    out = {}
    for e in m["manifest"]:
        p = root / e["path"]
        out[e["target_id"]] = p.read_bytes() if p.is_file() else None
    return out


def _old_mtime(root: Path, m: dict) -> None:
    for e in m["manifest"]:
        if e["status"] == "done":
            os.utime(root / e["path"], (1600000000, 1600000000))


def _mtime_ns(root: Path, m: dict) -> dict:
    return {e["target_id"]: os.stat(root / e["path"]).st_mtime_ns for e in m["manifest"] if e["status"] == "done"}


def _no_store(root: Path) -> None:
    assert not (root / "multiform-exports").exists()


def _mixed_targets() -> list[dict]:
    return [
        {"id": "t_long_md", "form": "long", "format": "md"},
        {"id": "t_card_json", "form": "card", "format": "json"},
        {"id": "t_qa_odt", "form": "qa", "format": "odt"},
        {"id": "t_long_html", "form": "long", "format": "html"},
        {"id": "t_card_md", "form": "card", "format": "md"},
        {"id": "t_card_html", "form": "card", "format": "html"},
        {"id": "t_qa_json", "form": "qa", "format": "json"},
        {"id": "t_qa_md", "form": "qa", "format": "md"},
    ]


# --------------------------------------------------------------------------- T01
def test_t01_schema_fixtures_errors_docs_help():
    assert len(SCHEMA_FILES) == 8
    assert sorted(p.name for p in SCHEMA_ROOT.glob("*.json")) == sorted(SCHEMA_FILES)
    for name in SCHEMA_FILES:
        raw = (SCHEMA_ROOT / name).read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw
        schema = json.loads(raw.decode("utf-8"))
        Draft202012Validator.check_schema(schema)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["additionalProperties"] is False
        assert "multiform-export" in schema["title"]

    src_raw = SOURCE.read_bytes()
    assert not src_raw.startswith(b"\xef\xbb\xbf") and b"\r" not in src_raw and src_raw.endswith(b"\n")
    src = json.loads(src_raw.decode("utf-8"))
    _validate("source", src)
    assert src["schema"] == "nf-multiform-export-source/1"
    assert digest({k: v for k, v in src.items() if k != "source_digest"}) == src["source_digest"]
    assert EXAMPLES["source"]["source_digest"] == src["source_digest"]
    assert EXAMPLES["source"]["sha256"] == sha256_hex(src_raw)
    assert EXAMPLES["source"]["bytes"] == len(src_raw)
    assert EXAMPLES["source"]["id"] == src["id"]
    assert len(src["units"]) == 4 and len(src["cards"]) == 4 and len(src["qa"]) == 4

    all_t = _targets("all")
    part_t = _targets("partial")
    _validate("request", {"schema": "nf-multiform-export-request/1", "targets": all_t})
    _validate("request", {"schema": "nf-multiform-export-request/1", "targets": part_t})
    assert len(all_t) == 9 and len({t["id"] for t in all_t}) == 9
    assert {(t["form"], t["format"]) for t in all_t} == {(f, m) for f in ("long", "card", "qa") for m in ("md", "json", "html")}
    assert len(part_t) == 6 and any(t["format"] == "odt" for t in part_t)

    assert EXAMPLES["complete"]["export_id"] == mfx.expected_export_id(src["id"], EXAMPLES["source"]["sha256"], None, all_t)
    assert EXAMPLES["partial"]["export_id"] == mfx.expected_export_id(src["id"], EXAMPLES["source"]["sha256"], None, part_t)
    assert EXAMPLES["complete"]["status"] == "complete" and EXAMPLES["partial"]["status"] == "partial"
    assert EXAMPLES["partial"]["counts"] == {"targets": 6, "done": 5, "failed": 1}
    assert len(EXAMPLES["complete"]["outputs"]) == 9 and len(EXAMPLES["partial"]["outputs"]) == 5
    assert EXAMPLES["partial"]["failed"][0]["target_id"] == "t_qa_odt"
    assert EXAMPLES["partial"]["failed"][0]["error"]["code"] == "unsupported_format"
    assert EXAMPLES["form_output_digests"] == {
        o["form"]: o["output_digest"] for o in EXAMPLES["complete"]["outputs"]
    }

    for code, exit_code in [("NF-MFX-001", 1), ("NF-MFX-002", 2), ("NF-MFX-003", 3),
                            ("NF-MFX-004", 1), ("NF-MFX-005", 1), ("NF-MFX-006", 3)]:
        assert code in ALL_CODES, code
        assert ALL_CODES[code]["exit"] == exit_code
        assert ALL_CODES[code]["message"] and ALL_CODES[code]["fix"]

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 103.") == 1
    for word in ["nf multiform-export", "nf-multiform-export/1", "NF-MFX-005", "NF-MFX-006", "MCP/Studio 如实未做"]:
        assert word in doc, word
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "test_v7_41_e2e" in plan and "task-109" in plan

    h = run_cli("multiform-export", "--help")
    assert h.returncode == 0
    for word in ["run", "show", "list", "retry", "verify", "export-retry"]:
        assert word in h.stdout, word
    for verb in ["run", "show", "list", "retry", "verify", "export-retry"]:
        hv = run_cli("multiform-export", verb, "--help")
        assert hv.returncode == 0, (verb, hv.stderr)


# --------------------------------------------------------------------------- T02
def test_t02_one_shot_all_forms_formats_manifest_and_digests(tmp_path):
    root = tmp_path / "root"
    src = _copy_source(root)
    r, env = _run(root, TARGETS_ALL, src, AT)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert env["ok"] is True and env["exit"] == 0 and env["error"] is None
    res = env["result"]
    _validate("run-result", res)
    m = res["manifest"]
    _validate("manifest", m)
    assert res["action"] == "run" and res["changed"] is True and res["idempotent"] is False
    assert res["manifest_path"] == EXAMPLES["complete"]["manifest"]
    assert m["schema"] == "nf-multiform-export/1"
    assert m["id"] == EXAMPLES["complete"]["export_id"]
    assert m["manifest_digest"] == EXAMPLES["complete"]["manifest_digest"]
    assert m["status"] == "complete" and m["counts"] == {"targets": 9, "done": 9, "failed": 0}
    assert m["attempt"] == 1 and len(m["history"]) == 1
    assert m["history"][0] == {"attempt": 1, "action": "run", "at": AT, "status": "complete",
                               "targets": 9, "done": 9, "failed": 0}
    assert m["source"] == {"id": "src_launch", "digest": EXAMPLES["source"]["sha256"],
                           "path": "sources/src_launch.json"}
    assert m["targets"] == _targets("all")
    assert m["manifest_digest"] == digest({k: v for k, v in m.items() if k != "manifest_digest"})
    assert res["run_digest"] == digest({k: v for k, v in res.items() if k != "run_digest"})
    assert "order_id" not in m

    assert len(m["manifest"]) == 9
    exp_by_id = {o["target_id"]: o for o in EXAMPLES["complete"]["outputs"]}
    for e in m["manifest"]:
        assert e["status"] == "done" and "error" not in e
        assert e["path"] == "multiform-exports/" + m["id"] + "/" + e["form"] + "-" + e["target_id"] + "." + e["format"]
        out = root / e["path"]
        assert out.is_file(), e["path"]
        data = out.read_bytes()
        assert len(data) == e["bytes"] and sha256_hex(data) == e["sha256"]
        assert e["output_digest"] == EXAMPLES["form_output_digests"][e["form"]]
        assert e["attempt"] == 1
        exp = exp_by_id[e["target_id"]]
        for key in ("form", "format", "path", "bytes", "sha256", "output_digest", "attempt"):
            assert e[key] == exp[key], (e["target_id"], key)
        assert b"\r" not in data and data.endswith(b"\n")
        if e["format"] == "json":
            parsed = json.loads(data.decode("utf-8"))
            assert data == canonical_bytes(parsed) + b"\n"
            assert parsed["form"] == e["form"] and parsed["id"] == "src_launch"
            if e["form"] == "card":
                assert len(parsed["cards"]) == 4
            if e["form"] == "qa":
                assert len(parsed["items"]) == 4
        elif e["format"] == "md":
            text = data.decode("utf-8")
            assert text.startswith("# ") and "星桥 3.0" in text
        else:
            text = data.decode("utf-8")
            assert text.startswith("<!doctype html>")
            assert 'data-form="' + e["form"] + '"' in text and text.rstrip().endswith("</html>")

    manifest_files = list((root / "multiform-exports" / "manifests").glob("*.json"))
    assert manifest_files == [_mpath(root, m["id"])]
    out_dir = root / "multiform-exports" / m["id"]
    assert len([p for p in out_dir.iterdir() if p.is_file()]) == 9
    raw = _mpath(root, m["id"]).read_bytes()
    assert raw == canonical_bytes(m) + b"\n" and b"\r" not in raw
    assert src.read_bytes() == SOURCE.read_bytes()
    assert not list((root / "multiform-exports" / "manifests").glob(".*.tmp-*"))

    vr, venv = _verify(root, m["id"])
    assert vr.returncode == 0 and venv["ok"] is True
    rep = venv["result"]
    _validate("verify", rep)
    assert rep["verified"] is True and rep["issues"] == [] and rep["items"][0]["issues"] == []
    assert rep["counts"] == {"manifests": 1, "valid": 1, "invalid": 0, "stale": 0,
                             "targets": 9, "done": 9, "failed": 0, "checked_outputs": 9}


# --------------------------------------------------------------------------- T03
def test_t03_invalid_inputs_rejected_zero_write(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    reqdir = tmp_path / "req"
    reqdir.mkdir()

    def expect(code: str, exit_code: int, targets: list[dict], at: str = AT, extra=()):
        p = _write_request(reqdir / "req.json", targets)
        r, env = _run(root, p, src, at, extra)
        assert r.returncode == exit_code, (r.stdout, r.stderr)
        assert env["ok"] is False and env["exit"] == exit_code
        assert env["error"]["code"] == code, env["error"]
        assert env["result"] is None
        _no_store(root)
        assert src.read_bytes() == SOURCE.read_bytes()

    expect("NF-MFX-001", 1, [{"id": "t_bad", "form": "slides", "format": "md"}])
    expect("NF-MFX-001", 1, [{"id": "t_dup", "form": "long", "format": "md"},
                             {"id": "t_dup", "form": "card", "format": "json"}])
    expect("NF-MFX-001", 1, [{"id": "../evil", "form": "long", "format": "md"}])
    expect("NF-MFX-001", 1, [])
    expect("NF-MFX-001", 1, [{"id": "t_ok", "form": "long", "format": "MD"}])
    expect("NF-MFX-001", 1, [{"id": "t_ok", "form": "long", "format": "md", "extra": True}])
    expect("NF-MFX-001", 1, [{"id": "t_ok", "form": "long"}])
    expect("NF-MFX-001", 1, _targets("all"), at="2026-13-99T99:99:99Z")
    expect("NF-MFX-001", 1, _targets("all"), extra=("--order-id", "bad id!"))

    p = _write_json(reqdir / "extra.json",
                    {"schema": "nf-multiform-export-request/1", "targets": _targets("all"), "extra": 1})
    r, env = _run(root, p, src, AT)
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFX-001" and env["result"] is None
    _no_store(root)

    p = _write_json(reqdir / "wrong.json",
                    {"schema": "nf-multiform-export-request/9", "targets": _targets("all")})
    r, env = _run(root, p, src, AT)
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFX-001" and env["result"] is None
    _no_store(root)

    r, env = _run(root, TARGETS_ALL, tmp_path / "nope.json", AT)
    assert r.returncode == 2 and env["error"]["code"] == "NF-MFX-002" and env["result"] is None
    _no_store(root)

    r, env = _run(root, tmp_path / "nope_req.json", src, AT)
    assert r.returncode == 2 and env["error"]["code"] == "NF-MFX-002" and env["result"] is None
    _no_store(root)

    bad = root / "sources" / "bad.json"
    bad.write_bytes(b"{not json\n")
    r, env = _run(root, TARGETS_ALL, bad, AT)
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFX-001" and env["result"] is None
    _no_store(root)
    bad.unlink()

    tam = root / "sources" / "tampered.json"
    obj = _load_json(src)
    obj["title"] = "changed title without digest"
    _write_json(tam, obj)
    r, env = _run(root, TARGETS_ALL, tam, AT)
    assert r.returncode == 3 and env["error"]["code"] == "NF-MFX-003" and env["result"] is None
    _no_store(root)
    tam.unlink()


# --------------------------------------------------------------------------- T04
def test_t04_partial_failure_isolation_and_honest_manifest(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    targets = _mixed_targets()
    eid = _eid_for(src, targets)
    blocked = root / "multiform-exports" / eid / "qa-t_qa_md.md"
    blocked.mkdir(parents=True)
    req = _write_request(tmp_path / "mixed.json", targets)

    r, env = _run(root, req, src, AT)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert env["ok"] is False and env["exit"] == 1 and env["error"]["code"] == "NF-MFX-005"
    assert env["error"]["message"] and env["error"]["fix"]
    res = env["result"]
    assert res is not None
    _validate("run-result", res)
    m = res["manifest"]
    _validate("manifest", m)
    assert res["status"] == "partial" and m["status"] == "partial"
    assert m["id"] == eid and m["counts"] == {"targets": 8, "done": 6, "failed": 2}
    assert m["manifest_digest"] == digest({k: v for k, v in m.items() if k != "manifest_digest"})
    assert m["history"] == [{"attempt": 1, "action": "run", "at": AT, "status": "partial",
                             "targets": 8, "done": 6, "failed": 2}]
    by = {e["target_id"]: e for e in m["manifest"]}
    odt = by["t_qa_odt"]
    assert odt["status"] == "failed" and odt["error"]["code"] == "unsupported_format"
    assert "odt" in odt["error"]["message"] and "md" in odt["error"]["message"]
    blocked_e = by["t_qa_md"]
    assert blocked_e["status"] == "failed" and blocked_e["error"]["code"] == "output_path_blocked"
    assert "qa-t_qa_md.md" in blocked_e["error"]["message"]
    for tid in ("t_qa_odt", "t_qa_md"):
        e = by[tid]
        assert e["bytes"] == 0 and e["sha256"] is None and e["output_digest"] is None and e["attempt"] == 1
    done_count = 0
    for e in m["manifest"]:
        if e["status"] == "done":
            done_count += 1
            assert "error" not in e
            p = root / e["path"]
            assert p.is_file()
            data = p.read_bytes()
            assert sha256_hex(data) == e["sha256"] and len(data) == e["bytes"]
            assert e["output_digest"] == EXAMPLES["form_output_digests"][e["form"]]
        else:
            assert not (root / e["path"]).is_file()
    assert done_count == 6
    assert blocked.is_dir()  # 绝不覆盖已有目录
    assert _mpath(root, eid).is_file() and _stored(root, eid) == m
    assert src.read_bytes() == SOURCE.read_bytes()
    assert not list((root / "multiform-exports" / "manifests").glob(".*.tmp-*"))

    vr, venv = _verify(root, eid)
    assert vr.returncode == 0 and venv["ok"] is True
    rep = venv["result"]
    _validate("verify", rep)
    assert rep["verified"] is True and rep["issues"] == []
    assert rep["items"][0]["status"] == "partial" and rep["items"][0]["valid"] is True
    assert rep["counts"] == {"manifests": 1, "valid": 1, "invalid": 0, "stale": 0,
                             "targets": 8, "done": 6, "failed": 2, "checked_outputs": 6}

    sr, sev = _show(root, eid)
    assert sr.returncode == 0 and sev["result"]["state"] == "current" and sev["result"]["status"] == "partial"
    _validate("show", sev["result"])
    lr, lev = _list(root)
    assert lr.returncode == 0
    lv = lev["result"]
    _validate("list", lv)
    assert lv["counts"] == {"exports": 1, "complete": 0, "partial": 1, "failed": 0, "stale": 0, "invalid": 0}
    assert lv["exports"][0]["id"] == eid and lv["exports"][0]["counts"]["failed"] == 2


# --------------------------------------------------------------------------- T05
def test_t05_all_failed_not_complete_and_missing_optional_content(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    allfail = _write_request(tmp_path / "allfail.json", [
        {"id": "t_qa_odt", "form": "qa", "format": "odt"},
        {"id": "t_long_rtf", "form": "long", "format": "rtf"},
    ])
    r, env = _run(root, allfail, src, AT)
    assert r.returncode == 1 and env["ok"] is False and env["error"]["code"] == "NF-MFX-005"
    res = env["result"]
    _validate("run-result", res)
    m = res["manifest"]
    _validate("manifest", m)
    assert m["status"] == "failed" and m["counts"] == {"targets": 2, "done": 0, "failed": 2}
    assert all(e["status"] == "failed" and e["error"]["code"] == "unsupported_format"
               and e["bytes"] == 0 and e["sha256"] is None and e["output_digest"] is None for e in m["manifest"])
    assert not (root / "multiform-exports" / m["id"]).exists()
    assert _mpath(root, m["id"]).is_file()
    assert res["status"] != "complete" and m["status"] != "complete"
    vr, venv = _verify(root, m["id"])
    assert vr.returncode == 0 and venv["result"]["verified"] is True
    assert venv["result"]["items"][0]["status"] == "failed" and venv["result"]["counts"]["checked_outputs"] == 0

    # 源缺可选 cards/qa（closed schema 允许缺省；source_digest 重算）→ 对应目标 missing_form_content 隔离
    stripped = _load_json(SOURCE)
    stripped.pop("cards")
    stripped.pop("qa")
    stripped["source_digest"] = digest({k: v for k, v in stripped.items() if k != "source_digest"})
    _validate("source", stripped)
    src2 = root / "sources" / "src_no_optional.json"
    _write_json(src2, stripped)
    targets = [
        {"id": "t_long_md", "form": "long", "format": "md"},
        {"id": "t_card_json", "form": "card", "format": "json"},
        {"id": "t_qa_md", "form": "qa", "format": "md"},
        {"id": "t_card_html", "form": "card", "format": "html"},
    ]
    req2 = _write_request(tmp_path / "noopt.json", targets)
    r2, env2 = _run(root, req2, src2, AT)
    assert r2.returncode == 1 and env2["error"]["code"] == "NF-MFX-005"
    res2 = env2["result"]
    _validate("run-result", res2)
    m2 = res2["manifest"]
    _validate("manifest", m2)
    assert m2["status"] == "partial" and m2["counts"] == {"targets": 4, "done": 1, "failed": 3}
    by = {e["target_id"]: e for e in m2["manifest"]}
    for tid in ("t_card_json", "t_card_html"):
        e = by[tid]
        assert e["status"] == "failed" and e["error"]["code"] == "missing_form_content"
        assert "cards" in e["error"]["message"]
        assert e["bytes"] == 0 and e["sha256"] is None and e["output_digest"] is None
    qa_e = by["t_qa_md"]
    assert qa_e["status"] == "failed" and qa_e["error"]["code"] == "missing_form_content"
    assert "qa" in qa_e["error"]["message"]
    assert by["t_long_md"]["status"] == "done"
    assert by["t_long_md"]["output_digest"] == EXAMPLES["form_output_digests"]["long"]
    vr2, venv2 = _verify(root, m2["id"])
    assert vr2.returncode == 0 and venv2["result"]["verified"] is True
    assert venv2["result"]["items"][0]["status"] == "partial" and venv2["result"]["counts"]["failed"] == 3
    lr, lev = _list(root)
    assert lev["result"]["counts"]["failed"] == 1 and lev["result"]["counts"]["partial"] == 1


# --------------------------------------------------------------------------- T06
def test_t06_retry_failed_only_success_untouched_to_complete(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    eid = EXAMPLES["complete"]["export_id"]
    blocked = root / "multiform-exports" / eid / "card-t_card_json.json"
    blocked.mkdir(parents=True)
    r, env = _run(root, TARGETS_ALL, src, AT)
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFX-005"
    m1 = env["result"]["manifest"]
    _validate("manifest", m1)
    assert m1["status"] == "partial" and m1["counts"] == {"targets": 9, "done": 8, "failed": 1}
    by1 = {e["target_id"]: e for e in m1["manifest"]}
    assert by1["t_card_json"]["status"] == "failed" and by1["t_card_json"]["error"]["code"] == "output_path_blocked"
    assert blocked.is_dir()

    _old_mtime(root, m1)
    old_mtimes = _mtime_ns(root, m1)
    old_bytes = _snapshot(root, m1)
    old_done = {e["target_id"]: copy.deepcopy(e) for e in m1["manifest"] if e["status"] == "done"}
    old_history = copy.deepcopy(m1["history"])
    old_digest = m1["manifest_digest"]

    blocked.rmdir()
    rr, re = _retry(root, eid, AT2)
    assert rr.returncode == 0, (rr.stdout, rr.stderr)
    assert re["ok"] is True and re["exit"] == 0 and re["error"] is None
    res = re["result"]
    _validate("retry-result", res)
    m2 = res["manifest"]
    _validate("manifest", m2)
    assert res["changed"] is True and res["already"] is False and res["retried"] == ["t_card_json"]
    assert res["status"] == "complete" and m2["status"] == "complete"
    assert m2["counts"] == {"targets": 9, "done": 9, "failed": 0}
    assert m2["attempt"] == 2 and len(m2["history"]) == 2
    assert m2["history"][0] == old_history[0]
    assert m2["history"][1] == {"attempt": 2, "action": "retry_failed", "at": AT2, "status": "complete",
                                "targets": 9, "done": 9, "failed": 0}
    assert m2["id"] == m1["id"] and m2["source"] == m1["source"] and m2["targets"] == m1["targets"]
    assert m2["manifest_digest"] != old_digest
    assert m2["manifest_digest"] == digest({k: v for k, v in m2.items() if k != "manifest_digest"})
    assert res["retry_digest"] == digest({k: v for k, v in res.items() if k != "retry_digest"})

    by2 = {e["target_id"]: e for e in m2["manifest"]}
    for tid, old_e in old_done.items():
        e = by2[tid]
        assert e == old_e, tid
        assert e["attempt"] == 1
        assert (root / e["path"]).read_bytes() == old_bytes[tid]
        assert os.stat(root / e["path"]).st_mtime_ns == old_mtimes[tid], tid
    fixed = by2["t_card_json"]
    assert fixed["status"] == "done" and "error" not in fixed and fixed["attempt"] == 2
    assert fixed["output_digest"] == EXAMPLES["form_output_digests"]["card"]
    data = (root / fixed["path"]).read_bytes()
    assert len(data) == fixed["bytes"] and sha256_hex(data) == fixed["sha256"]
    assert _mpath(root, eid).read_bytes() == canonical_bytes(m2) + b"\n"
    assert [p.name for p in (root / "multiform-exports" / "manifests").iterdir()] == [eid + ".json"]
    assert src.read_bytes() == SOURCE.read_bytes()

    vr, venv = _verify(root, eid)
    assert vr.returncode == 0 and venv["result"]["verified"] is True
    assert venv["result"]["items"][0]["status"] == "complete"
    assert venv["result"]["counts"] == {"manifests": 1, "valid": 1, "invalid": 0, "stale": 0,
                                        "targets": 9, "done": 9, "failed": 0, "checked_outputs": 9}


# --------------------------------------------------------------------------- T07
def test_t07_retry_retries_only_failed_each_round(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    targets = _mixed_targets()
    eid = _eid_for(src, targets)
    blocked = root / "multiform-exports" / eid / "qa-t_qa_md.md"
    blocked.mkdir(parents=True)
    req = _write_request(tmp_path / "mixed.json", targets)
    r, env = _run(root, req, src, AT)
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFX-005"
    m1 = env["result"]["manifest"]
    assert m1["status"] == "partial" and m1["counts"] == {"targets": 8, "done": 6, "failed": 2}
    _old_mtime(root, m1)
    old_mtimes = _mtime_ns(root, m1)
    old_bytes = _snapshot(root, m1)
    old_done = {e["target_id"]: copy.deepcopy(e) for e in m1["manifest"] if e["status"] == "done"}

    blocked.rmdir()
    rr, re = _retry(root, eid, AT2)
    assert rr.returncode == 1 and re["ok"] is False and re["error"]["code"] == "NF-MFX-005"
    res = re["result"]
    _validate("retry-result", res)
    m2 = res["manifest"]
    _validate("manifest", m2)
    assert m2["status"] == "partial" and m2["counts"] == {"targets": 8, "done": 7, "failed": 1}
    assert res["retried"] == ["t_qa_odt", "t_qa_md"] and res["changed"] is True and res["already"] is False
    assert m2["attempt"] == 2 and len(m2["history"]) == 2
    assert m2["history"][1]["action"] == "retry_failed" and m2["history"][1]["status"] == "partial"
    by2 = {e["target_id"]: e for e in m2["manifest"]}
    assert by2["t_qa_md"]["status"] == "done" and by2["t_qa_md"]["attempt"] == 2
    assert "error" not in by2["t_qa_md"]
    data = (root / by2["t_qa_md"]["path"]).read_bytes()
    assert len(data) == by2["t_qa_md"]["bytes"] and sha256_hex(data) == by2["t_qa_md"]["sha256"]
    assert by2["t_qa_odt"]["status"] == "failed" and by2["t_qa_odt"]["attempt"] == 2
    assert by2["t_qa_odt"]["error"]["code"] == "unsupported_format"
    for tid, old_e in old_done.items():
        assert by2[tid] == old_e, tid
        assert (root / old_e["path"]).read_bytes() == old_bytes[tid]
        assert os.stat(root / old_e["path"]).st_mtime_ns == old_mtimes[tid], tid

    # 第三轮：只重试仍 failed 的 t_qa_odt；上一轮已成功的 t_qa_md 与更早成功项都不动
    _old_mtime(root, m2)
    m2_mtimes = _mtime_ns(root, m2)
    m2_bytes = _snapshot(root, m2)
    m2_entries = {e["target_id"]: copy.deepcopy(e) for e in m2["manifest"]}
    m2_digest = m2["manifest_digest"]
    rr3, re3 = _retry(root, eid, AT3)
    assert rr3.returncode == 1 and re3["error"]["code"] == "NF-MFX-005"
    res3 = re3["result"]
    _validate("retry-result", res3)
    m3 = res3["manifest"]
    _validate("manifest", m3)
    assert res3["retried"] == ["t_qa_odt"]
    assert m3["status"] == "partial" and m3["counts"] == {"targets": 8, "done": 7, "failed": 1}
    assert m3["attempt"] == 3 and [h["action"] for h in m3["history"]] == ["run", "retry_failed", "retry_failed"]
    assert m3["history"][2]["at"] == AT3 and m3["manifest_digest"] != m2_digest
    by3 = {e["target_id"]: e for e in m3["manifest"]}
    assert by3["t_qa_odt"]["status"] == "failed" and by3["t_qa_odt"]["attempt"] == 3
    for tid, prev in m2_entries.items():
        if tid == "t_qa_odt":
            continue
        assert by3[tid] == prev, tid
        assert (root / prev["path"]).read_bytes() == m2_bytes[tid]
        assert os.stat(root / prev["path"]).st_mtime_ns == m2_mtimes[tid], tid
    vr, venv = _verify(root, eid)
    assert vr.returncode == 0 and venv["result"]["verified"] is True
    assert venv["result"]["items"][0]["status"] == "partial"
    assert venv["result"]["counts"]["done"] == 7 and venv["result"]["counts"]["failed"] == 1


# --------------------------------------------------------------------------- T08
def test_t08_retry_write_gates_and_no_failed_idempotence(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    r, env = _run(root, TARGETS_PARTIAL, src, AT)
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFX-005"
    m = env["result"]["manifest"]
    eid = m["id"]
    mpath = _mpath(root, eid)
    raw0 = mpath.read_bytes()
    _old_mtime(root, m)
    mt0 = _mtime_ns(root, m)
    snap0 = _snapshot(root, m)

    for flags in [("--failed-only",), ("--confirm",), ()]:
        rr = run_cli("--json", "multiform-export", "retry", str(mpath), "--root", str(root), *flags)
        e = rr.json()
        assert rr.returncode == 1 and e["ok"] is False and e["error"]["code"] == "NF-MFX-004"
        assert e["result"] is None
        assert mpath.read_bytes() == raw0
        assert _mtime_ns(root, m) == mt0 and _snapshot(root, m) == snap0
        assert _stored(root, eid) == m

    rr = run_cli("--json", "multiform-export", "retry", "mfx_0000000000000000", "--root", str(root),
                 "--failed-only", "--confirm")
    e = rr.json()
    assert rr.returncode == 2 and e["error"]["code"] == "NF-MFX-002" and e["result"] is None
    assert [p.name for p in (root / "multiform-exports" / "manifests").iterdir()] == [eid + ".json"]

    # complete manifest → retry --failed-only --confirm is a byte-identical no-op
    root2 = tmp_path / "r2"
    src2 = _copy_source(root2)
    r2, env2 = _run(root2, TARGETS_ALL, src2, AT)
    assert r2.returncode == 0 and env2["ok"] is True
    eid2 = EXAMPLES["complete"]["export_id"]
    mp2 = _mpath(root2, eid2)
    raw_before = mp2.read_bytes()
    m2 = _stored(root2, eid2)
    _old_mtime(root2, m2)
    mt_before = _mtime_ns(root2, m2)
    snap_before = _snapshot(root2, m2)
    rr, re = _retry(root2, eid2, at="2030-01-01T00:00:00Z")
    assert rr.returncode == 0 and re["ok"] is True and re["error"] is None
    res = re["result"]
    _validate("retry-result", res)
    assert res["already"] is True and res["changed"] is False and res["retried"] == []
    assert res["status"] == "complete" and res["manifest"] == m2
    assert res["retry_digest"] == digest({k: v for k, v in res.items() if k != "retry_digest"})
    assert mp2.read_bytes() == raw_before
    assert _mtime_ns(root2, m2) == mt_before and _snapshot(root2, m2) == snap_before


# --------------------------------------------------------------------------- T09
def test_t09_show_list_verify_readonly_and_honest_partial(tmp_path):
    empty = tmp_path / "empty"
    lr, le = _list(empty)
    assert lr.returncode == 0 and le["ok"] is True
    lv = le["result"]
    _validate("list", lv)
    assert lv["exports"] == [] and lv["invalid"] == []
    assert lv["counts"] == {"exports": 0, "complete": 0, "partial": 0, "failed": 0, "stale": 0, "invalid": 0}
    assert not empty.exists()

    vr, ve = _verify(empty)
    assert vr.returncode == 0 and ve["result"]["verified"] is True
    assert ve["result"]["counts"]["manifests"] == 0 and ve["result"]["scope"]["kind"] == "root"
    assert not empty.exists()

    for verb in ("show", "verify"):
        rr = run_cli("--json", "multiform-export", verb, "mfx_0000000000000000", "--root", str(empty))
        ee = rr.json()
        assert rr.returncode == 2 and ee["error"]["code"] == "NF-MFX-002" and ee["result"] is None
        assert not empty.exists()
    rr = run_cli("--json", "multiform-export", "retry", "mfx_0000000000000000", "--root", str(empty),
                 "--failed-only", "--confirm")
    ee = rr.json()
    assert rr.returncode == 2 and ee["error"]["code"] == "NF-MFX-002" and ee["result"] is None
    assert not empty.exists()

    root = tmp_path / "r"
    src = _copy_source(root)
    r, env = _run(root, TARGETS_ALL, src, AT)
    assert r.returncode == 0
    m = env["result"]["manifest"]
    eid = m["id"]
    mp = _mpath(root, eid)

    sr, se = _show(root, eid)
    assert sr.returncode == 0 and se["ok"] is True
    sv = se["result"]
    _validate("show", sv)
    assert sv["state"] == "current" and sv["status"] == "complete" and sv["counts"] == m["counts"]
    assert sv["manifest"] == m and sv["issues"] == []
    assert sv["show_digest"] == digest({k: v for k, v in sv.items() if k != "show_digest"})

    sr2, se2 = _show(None, str(mp))
    assert sr2.returncode == 0 and se2["result"]["state"] == "current"
    assert se2["result"]["manifest_path"] == "multiform-exports/manifests/" + eid + ".json"

    lr, le = _list(root)
    lv = le["result"]
    _validate("list", lv)
    assert lr.returncode == 0
    assert lv["counts"] == {"exports": 1, "complete": 1, "partial": 0, "failed": 0, "stale": 0, "invalid": 0}
    assert lv["exports"][0]["id"] == eid and lv["exports"][0]["status"] == "complete"
    assert lv["exports"][0]["stale"] is False and lv["invalid"] == []
    assert lv["list_digest"] == digest({k: v for k, v in lv.items() if k != "list_digest"})

    vr, ve = _verify(root)
    assert vr.returncode == 0 and ve["ok"] is True
    vv = ve["result"]
    _validate("verify", vv)
    assert vv["verified"] is True and vv["scope"] == {"kind": "root", "target": None}
    assert vv["checks"] == list(mfx.VERIFY_CHECKS)
    assert vv["counts"] == {"manifests": 1, "valid": 1, "invalid": 0, "stale": 0,
                            "targets": 9, "done": 9, "failed": 0, "checked_outputs": 9}
    assert vv["issues"] == [] and vv["items"][0]["valid"] is True
    assert vv["verify_digest"] == digest({k: v for k, v in vv.items() if k != "verify_digest"})

    vr2, ve2 = _verify(None, str(mp))
    assert vr2.returncode == 0 and ve2["result"]["verified"] is True
    assert ve2["result"]["scope"] == {"kind": "manifest", "target": "multiform-exports/manifests/" + eid + ".json"}

    root2 = tmp_path / "r2"
    src2 = _copy_source(root2)
    r2, env2 = _run(root2, TARGETS_PARTIAL, src2, AT)
    assert r2.returncode == 1 and env2["error"]["code"] == "NF-MFX-005"
    m2 = env2["result"]["manifest"]
    eid2 = m2["id"]
    assert eid2 == EXAMPLES["partial"]["export_id"]
    sr, se = _show(root2, eid2)
    sv = se["result"]
    _validate("show", sv)
    assert sr.returncode == 0 and sv["state"] == "current" and sv["status"] == "partial"
    assert sv["counts"] == {"targets": 6, "done": 5, "failed": 1}
    vr, ve = _verify(root2, eid2)
    vv = ve["result"]
    _validate("verify", vv)
    assert vr.returncode == 0 and vv["verified"] is True
    assert vv["items"][0]["status"] == "partial"
    assert vv["counts"]["done"] == 5 and vv["counts"]["failed"] == 1 and vv["counts"]["checked_outputs"] == 5
    lr, le = _list(root2)
    assert le["result"]["counts"]["partial"] == 1 and le["result"]["counts"]["invalid"] == 0
    assert le["result"]["exports"][0]["status"] == "partial"


# --------------------------------------------------------------------------- T10
def test_t10_tampered_and_missing_outputs_fail_closed(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    r, env = _run(root, TARGETS_ALL, src, AT)
    assert r.returncode == 0
    m = env["result"]["manifest"]
    eid = m["id"]
    mp = _mpath(root, eid)
    by = {e["target_id"]: e for e in m["manifest"]}
    target = "t_long_md"
    outp = root / by[target]["path"]
    original = outp.read_bytes()
    other_path = root / by["t_qa_html"]["path"]
    other_orig = other_path.read_bytes()
    raw_manifest = mp.read_bytes()

    outp.write_bytes(original + b"tampered\n")
    vr, ve = _verify(root, eid)
    assert vr.returncode == 3 and ve["ok"] is False and ve["error"]["code"] == "NF-MFX-003"
    rep = ve["result"]
    _validate("verify", rep)
    assert rep["verified"] is False
    codes = {i["code"] for i in rep["issues"]}
    assert "output_tampered" in codes
    assert rep["items"][0]["valid"] is False and rep["items"][0]["stale"] is False
    assert rep["counts"]["invalid"] == 1 and rep["counts"]["valid"] == 0 and rep["counts"]["stale"] == 0

    sr = run_cli("--json", "multiform-export", "show", eid, "--root", str(root))
    se = sr.json()
    assert sr.returncode == 3 and se["error"]["code"] == "NF-MFX-003"

    lr, le = _list(root)
    lv = le["result"]
    _validate("list", lv)
    assert lr.returncode == 0 and lv["exports"] == []
    assert len(lv["invalid"]) == 1 and lv["invalid"][0]["code"] == "NF-MFX-003"
    assert lv["counts"]["invalid"] == 1

    rr, re = _retry(root, eid)
    assert rr.returncode == 3 and re["ok"] is False and re["error"]["code"] == "NF-MFX-003"
    assert re["result"] is None
    assert mp.read_bytes() == raw_manifest
    assert other_path.read_bytes() == other_orig
    assert _stored(root, eid) == m

    outp.write_bytes(original)
    vr, ve = _verify(root, eid)
    assert vr.returncode == 0 and ve["result"]["verified"] is True

    other_path.unlink()
    vr, ve = _verify(root, eid)
    assert vr.returncode == 3 and ve["error"]["code"] == "NF-MFX-003"
    assert "output_missing" in {i["code"] for i in ve["result"]["issues"]}
    rr, re = _retry(root, eid)
    assert rr.returncode == 3 and re["error"]["code"] == "NF-MFX-003"
    assert mp.read_bytes() == raw_manifest
    other_path.write_bytes(other_orig)
    vr, ve = _verify(root, eid)
    assert vr.returncode == 0 and ve["result"]["verified"] is True


# --------------------------------------------------------------------------- T11
def test_t11_tampered_manifest_digest_schema_paths_and_lie_fail(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    r, env = _run(root, TARGETS_ALL, src, AT)
    assert r.returncode == 0
    m0 = env["result"]["manifest"]
    eid = m0["id"]
    mp = _mpath(root, eid)
    raw0 = mp.read_bytes()

    def tampered_check(mutator, expected_codes):
        m = copy.deepcopy(m0)
        mutator(m)
        data = canonical_bytes(m) + b"\n"
        mp.write_bytes(data)
        vr, ve = _verify(root, eid)
        assert vr.returncode == 3, (m["manifest_digest"], ve)
        assert ve["error"]["code"] == "NF-MFX-003"
        rep = ve["result"]
        _validate("verify", rep)
        assert rep["verified"] is False
        codes = {i["code"] for i in rep["issues"]}
        assert codes & set(expected_codes), codes
        sr = run_cli("--json", "multiform-export", "show", eid, "--root", str(root))
        ser = sr.json()
        assert sr.returncode == 3 and ser["error"]["code"] == "NF-MFX-003"
        rr = run_cli("--json", "multiform-export", "retry", eid, "--root", str(root), "--failed-only", "--confirm")
        rer = rr.json()
        assert rr.returncode == 3 and rer["error"]["code"] == "NF-MFX-003" and rer["result"] is None
        assert mp.read_bytes() == data
        mp.write_bytes(raw0)

    def mut_digest(m):
        m["manifest_digest"] = "0" * 64

    tampered_check(mut_digest, {"manifest_digest_mismatch"})

    def mut_bytes(m):
        m["manifest"][0]["bytes"] += 1
        _seal(m)

    tampered_check(mut_bytes, {"output_tampered"})

    def mut_extra(m):
        m["extra"] = "not allowed in closed schema"

    tampered_check(mut_extra, {"manifest_schema_invalid"})

    def mut_path_other(m):
        m["manifest"][0]["path"] = "multiform-exports/" + m["id"] + "/long-t_long_json.json"
        _seal(m)

    tampered_check(mut_path_other, {"entry_path_mismatch"})

    def mut_path_escape(m):
        m["manifest"][0]["path"] = "multiform-exports/" + m["id"] + "/../../escape.md"
        _seal(m)

    tampered_check(mut_path_escape, {"manifest_schema_invalid"})

    def mut_lie_failed(m):
        e = m["manifest"][0]
        assert e["target_id"] == "t_long_md" and e["format"] == "md"
        e["status"] = "failed"
        e["bytes"] = 0
        e["sha256"] = None
        e["output_digest"] = None
        e["error"] = {"code": "unsupported_format", "message": "fake failure for supported md"}
        m["counts"] = {"targets": 9, "done": 8, "failed": 1}
        m["status"] = "partial"
        m["history"][0].update({"status": "partial", "done": 8, "failed": 1})
        _seal(m)

    tampered_check(mut_lie_failed, {"entry_error_mismatch"})

    # 清单被复制到非受控路径：语义 manifest_path_mismatch → tamper；retry 零写
    other = tmp_path / "copied.json"
    other.write_bytes(raw0)
    vr = run_cli("--json", "multiform-export", "verify", str(other), "--root", str(root))
    ver = vr.json()
    assert vr.returncode == 3 and ver["error"]["code"] == "NF-MFX-003"
    assert "manifest_path_mismatch" in {i["code"] for i in ver["result"]["issues"]}
    rr = run_cli("--json", "multiform-export", "retry", str(other), "--root", str(root), "--failed-only", "--confirm")
    assert rr.returncode == 3 and rr.json()["error"]["code"] == "NF-MFX-003"
    other.unlink()
    assert mp.read_bytes() == raw0

    vr, ve = _verify(root, eid)
    assert vr.returncode == 0 and ve["result"]["verified"] is True


# --------------------------------------------------------------------------- T12
def test_t12_changed_or_missing_source_is_stale_zero_write_and_recoverable(tmp_path):
    root = tmp_path / "r"
    src = _copy_source(root)
    targets = _mixed_targets()
    eid = _eid_for(src, targets)
    blocked = root / "multiform-exports" / eid / "qa-t_qa_md.md"
    blocked.mkdir(parents=True)
    req = _write_request(tmp_path / "mixed.json", targets)
    r, env = _run(root, req, src, AT)
    assert r.returncode == 1 and env["error"]["code"] == "NF-MFX-005"
    m = env["result"]["manifest"]
    assert m["status"] == "partial" and m["counts"] == {"targets": 8, "done": 6, "failed": 2}
    mp = _mpath(root, eid)
    raw_manifest = mp.read_bytes()
    orig_src = src.read_bytes()

    src.write_bytes(orig_src + b"\n")
    vr, ve = _verify(root, eid)
    assert vr.returncode == 3 and ve["ok"] is False and ve["error"]["code"] == "NF-MFX-006"
    rep = ve["result"]
    _validate("verify", rep)
    assert rep["verified"] is False and rep["items"][0]["stale"] is True
    assert "source_changed" in {i["code"] for i in rep["issues"]}
    assert rep["counts"]["stale"] == 1 and rep["counts"]["invalid"] == 0

    sr, se = _show(root, eid)
    assert sr.returncode == 3 and se["error"]["code"] == "NF-MFX-006"
    sv = se["result"]
    _validate("show", sv)
    assert sv["state"] == "stale" and sv["status"] == "partial" and sv["manifest"] == m
    assert sv["issues"] and sv["issues"][0]["code"] == "source_changed"

    lr, le = _list(root)
    lv = le["result"]
    _validate("list", lv)
    assert lr.returncode == 0 and lv["counts"]["stale"] == 1 and lv["counts"]["invalid"] == 0
    assert lv["exports"][0]["id"] == eid and lv["exports"][0]["stale"] is True

    blocked.rmdir()
    rr, re = _retry(root, eid)
    assert rr.returncode == 3 and re["error"]["code"] == "NF-MFX-006" and re["result"] is None
    assert mp.read_bytes() == raw_manifest and _stored(root, eid) == m
    assert not (root / "multiform-exports" / eid / "qa-t_qa_md.md").exists()

    src.write_bytes(orig_src)
    vr, ve = _verify(root, eid)
    assert vr.returncode == 0 and ve["result"]["verified"] is True
    assert ve["result"]["items"][0]["status"] == "partial"
    sr, se = _show(root, eid)
    assert sr.returncode == 0 and se["result"]["state"] == "current"
    lr, le = _list(root)
    assert le["result"]["counts"]["stale"] == 0 and le["result"]["exports"][0]["stale"] is False

    rr, re = _retry(root, eid, AT2)
    assert rr.returncode == 1 and re["error"]["code"] == "NF-MFX-005"
    m3 = re["result"]["manifest"]
    _validate("manifest", m3)
    assert m3["status"] == "partial" and m3["counts"] == {"targets": 8, "done": 7, "failed": 1}
    by3 = {e["target_id"]: e for e in m3["manifest"]}
    assert by3["t_qa_md"]["status"] == "done" and by3["t_qa_md"]["attempt"] == 2
    assert by3["t_qa_odt"]["status"] == "failed" and by3["t_qa_odt"]["attempt"] == 2
    vr, ve = _verify(root, eid)
    assert vr.returncode == 0 and ve["result"]["verified"] is True

    src.rename(root / "sources" / "moved.json")
    vr, ve = _verify(root, eid)
    assert vr.returncode == 3 and ve["error"]["code"] == "NF-MFX-006"
    assert "source_missing" in {i["code"] for i in ve["result"]["issues"]}
    rr, re = _retry(root, eid, AT3)
    assert rr.returncode == 3 and re["error"]["code"] == "NF-MFX-006"
    assert _stored(root, eid) == m3
    (root / "sources" / "moved.json").rename(src)
    vr, ve = _verify(root, eid)
    assert vr.returncode == 0 and ve["result"]["verified"] is True


# --------------------------------------------------------------------------- T13
def test_t13_cli_json_human_determinism_order_id_and_perf(tmp_path):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    h = run_cli("multiform-export", "run", "--help")
    assert h.returncode == 0
    for word in ["--source", "--targets", "--at", "--order-id"]:
        assert word in h.stdout, word
    h = run_cli("multiform-export", "retry", "--help")
    assert h.returncode == 0
    for word in ["--failed-only", "--confirm", "export-retry"]:
        assert word in h.stdout, word
    h = run_cli("multiform-export", "verify", "--help")
    assert h.returncode == 0 and "MANIFEST" in h.stdout
    h = run_cli("multiform-export", "export-retry", "--help")
    assert h.returncode == 0 and "--failed-only" in h.stdout and "--confirm" in h.stdout
    h = run_cli("multiform-export", "list", "--help")
    assert h.returncode == 0 and "--root" in h.stdout
    h = run_cli("multiform-export", "show", "--help")
    assert h.returncode == 0 and "MANIFEST" in h.stdout

    root = tmp_path / "human"
    src = _copy_source(root)
    hp = run_cli("multiform-export", "run", "--root", str(root), "--source", str(src),
                 "--targets", str(TARGETS_ALL), "--at", AT)
    assert hp.returncode == 0, (hp.stdout, hp.stderr)
    assert "multiform-export run ✓" in hp.stdout and "manifest_digest=" in hp.stdout
    assert "[done] t_long_md" in hp.stdout and "status=complete" in hp.stdout
    assert hp.stderr == ""

    rootp = tmp_path / "part"
    srcp = _copy_source(rootp)
    hp2 = run_cli("multiform-export", "run", "--root", str(rootp), "--source", str(srcp),
                  "--targets", str(TARGETS_PARTIAL), "--at", AT)
    assert hp2.returncode == 1
    assert "NF-MFX-005" in hp2.stderr
    assert EXAMPLES["partial"]["export_id"] in hp2.stdout

    rootj = tmp_path / "json"
    srcj = _copy_source(rootj)
    rj, ej = _run(rootj, TARGETS_ALL, srcj, AT)
    assert set(ej) == {"ok", "exit", "result", "error"}
    assert ej["ok"] is True and ej["exit"] == 0 and ej["error"] is None
    assert rj.stdout.count("\n") == 1 and rj.stdout.strip().startswith("{")
    _validate("run-result", ej["result"])

    ra = tmp_path / "a"
    rb = tmp_path / "b"
    sa = _copy_source(ra)
    sb = _copy_source(rb)
    r1, e1 = _run(ra, TARGETS_ALL, sa, AT)
    r2, e2 = _run(rb, TARGETS_ALL, sb, AT)
    assert r1.returncode == 0 and r2.returncode == 0
    m1 = e1["result"]["manifest"]
    m2 = e2["result"]["manifest"]
    assert m1["manifest_digest"] == m2["manifest_digest"] == EXAMPLES["complete"]["manifest_digest"]
    assert _mpath(ra, m1["id"]).read_bytes() == _mpath(rb, m2["id"]).read_bytes()
    assert [e["sha256"] for e in m1["manifest"]] == [e["sha256"] for e in m2["manifest"]]

    ar = run_cli("--json", "multiform-export", "export-retry", m1["id"], "--root", str(ra),
                 "--failed-only", "--confirm")
    ae = ar.json()
    assert ar.returncode == 0 and ae["ok"] is True
    _validate("retry-result", ae["result"])
    assert ae["result"]["already"] is True and ae["result"]["changed"] is False

    ro = tmp_path / "ordered"
    so = _copy_source(ro)
    ror, eoe = _run(ro, TARGETS_PARTIAL, so, AT, ("--order-id", "ord_launch_41"))
    assert ror.returncode == 1 and eoe["error"]["code"] == "NF-MFX-005"
    mo = eoe["result"]["manifest"]
    _validate("manifest", mo)
    assert mo["order_id"] == "ord_launch_41"
    expected_ord = mfx.expected_export_id("src_launch", EXAMPLES["source"]["sha256"], "ord_launch_41", _targets("partial"))
    assert mo["id"] == expected_ord and expected_ord != EXAMPLES["partial"]["export_id"]
    vr, ve = _verify(ro, mo["id"])
    assert vr.returncode == 0 and ve["result"]["verified"] is True

    rp = tmp_path / "perf"
    sp = _copy_source(rp)
    t0 = time.perf_counter()
    rr, ee = _run(rp, TARGETS_ALL, sp, AT)
    t1 = time.perf_counter()
    assert rr.returncode == 0 and ee["result"]["counts"]["done"] == 9
    perf_results.append(perf_gate.check_samples("v7_41_e2e.t1_minus_t0.max", budget_ms=30000.0, metric="max", samples_ms=[(t1 - t0) * 1000.0], environment=_perf_env))
    t2 = time.perf_counter()
    vr, ve = _verify(rp, EXAMPLES["complete"]["export_id"])
    t3 = time.perf_counter()
    assert vr.returncode == 0 and ve["result"]["verified"] is True
    perf_results.append(perf_gate.check_samples("v7_41_e2e.t3_minus_t2.max", budget_ms=30000.0, metric="max", samples_ms=[(t3 - t2) * 1000.0], environment=_perf_env))
    perf_gate.enforce(perf_results)


# --------------------------------------------------------------------------- T14
def test_t14_regression_hygiene_docs_and_no_temp_leaks():
    for cmd, words in [("form-pack", ["validate", "project", "verify"]),
                       ("multiform", ["build", "show", "verify"]),
                       ("delivery-spec", ["generate", "outputs", "verify"]),
                       ("delivery-receipt", ["deliver", "status", "verify"])]:
        r = run_cli(cmd, "--help")
        assert r.returncode == 0, (cmd, r.stderr)
        for word in words:
            assert word in r.stdout, (cmd, word)
    root_help = run_cli("--help")
    assert root_help.returncode == 0 and "multiform-export" in root_help.stdout and "multiform" in root_help.stdout

    git = shutil.which("git")
    if git:
        paths = ["app/cli/nf_app/form_pack.py", "app/cli/nf_app/multiform.py", "app/cli/nf_app/delivery_spec.py",
                 "app/cli/nf_app/delivery_receipt.py", "app/cli/nf_app/repair.py", "app/cli/nf_app/canonical.py",
                 "app/cli/nf_app/errors.py"]
        p = subprocess.run([git, "-C", str(REPO), "diff", "--name-only", "--", *paths],
                           capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0 and p.stdout.strip() == "", p.stdout

    files = [
        REPO / "app" / "cli" / "nf_app" / "multiform_export.py",
        REPO / "app" / "cli" / "nf_app" / "commands" / "multiform_export_cmd.py",
        REPO / "app" / "cli" / "nf_app" / "cli.py",
        REPO / "app" / "schema" / "error_codes.json",
        REPO / "app" / "docs" / "CLI.md",
        REPO / "app" / "tests" / "test_v7_41_e2e.py",
        PLAN_DOC,
    ]
    files += sorted(SCHEMA_ROOT.glob("*.json")) + sorted(FX.glob("*.json"))
    assert len(list(SCHEMA_ROOT.glob("*.json"))) == 8
    for f in files:
        data = f.read_bytes()
        assert data, f
        assert not data.startswith(b"\xef\xbb\xbf"), f
        assert b"\r" not in data, f
        data.decode("utf-8")
        if f.suffix == ".json":
            json.loads(data.decode("utf-8"))

    doc = CLI_DOC.read_text(encoding="utf-8")
    assert doc.count("## 103.") == 1 and "nf multiform-export" in doc
    assert "NF-MFX-006" in doc and "MCP/Studio 如实未做" in doc
    plan = PLAN_DOC.read_text(encoding="utf-8")
    assert "## 10." in plan and "test_v7_41_e2e" in plan and "task-109" in plan

    ec = json.loads((SCHEMA_DIR / "error_codes.json").read_text(encoding="utf-8"))
    codes = [c["code"] for c in ec["codes"]]
    assert len(codes) == len(set(codes))
    for code in ("NF-FPK-006", "NF-MFM-006", "NF-MFX-001", "NF-MFX-002", "NF-MFX-003",
                 "NF-MFX-004", "NF-MFX-005", "NF-MFX-006"):
        assert code in codes, code

    for base in (REPO / "app" / "cli" / "nf_app", REPO / "app" / "fixtures" / "multiform_export", SCHEMA_ROOT):
        bad = [p.name for p in base.iterdir() if ".tmp-" in p.name or p.name.startswith("undefined") or p.name == "temp"]
        assert not bad, (base, bad)
