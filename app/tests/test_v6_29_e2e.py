"""V6-29 交付形态注册表：14 道验收 + 域包第四形态纯数据 + 订单必选/预检/归档回归。"""

from __future__ import annotations

import copy
import json
import subprocess
import time
import uuid
from pathlib import Path

import jsonschema
import pytest

from conftest import REPO, run_cli_inprocess as run_cli
import perf_gate

AT = "2026-12-17T12:00:00+08:00"
AT2 = "2026-12-17T12:30:00+08:00"
D1 = "1" * 64
SCHEMA_DIR = REPO / "app" / "schema"
DELIVERY_FORMS_DIR = REPO / "app" / "fixtures" / "delivery-forms"


def _jsonschema(name: str, doc: dict) -> None:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} schema 不合法: {[e.message for e in errs]}"


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0, env
    return env["result"]


def _cli(*args: str, stdin: bytes | None = None):
    return run_cli("--json", *args, stdin=stdin)


def _cli_ok(*args: str, stdin: bytes | None = None) -> dict:
    res = _cli(*args, stdin=stdin)
    env = res.envelope()
    assert env["exit"] == 0, env
    return env["result"]


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    return path


def _short_brief(version: str = "1.0.0") -> dict:
    units = [
        {"id": "title", "kind": "title", "required": True, "order": 1, "min": 1, "max": 1},
        {"id": "summary", "kind": "summary", "required": True, "order": 2, "min": 1},
        {"id": "sources", "kind": "claim_refs", "required": True, "order": 3, "min": 1},
    ]
    return {
        "schema": "nf-delivery-form/1", "id": "short_brief", "title": "短简报", "version": version,
        "units": units, "required_units": ["title", "summary", "sources"],
        "order": ["title", "summary", "sources"],
        "target_formats": ["md", "html"],
        "checks": ["required_units", "ordered_units", "target_formats_supported"],
    }


def _put_form(root: Path, pack: str, form: dict, filename: str | None = None) -> Path:
    p = root / "domain_packs" / "installed" / pack / "forms" / (filename or (str(form.get("id") or "bad") + ".json"))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(form, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    return p


def _patch(**over) -> dict:
    p = {
        "inputs": [{"slot": "SLT-01", "uri": "a.md", "digest": D1, "kind": "file"}],
        "recipe": {"id": "rcp", "version": "1.0.0", "digest": "b" * 64},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": True}],
        "gates": [{"id": "g-1", "mode": "block"}],
    }
    p.update(over)
    return p


def _plan() -> dict:
    return {
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a" * 32},
        "steps": [{"id": "S01", "node": "N02", "stage": "N01", "executor": "module",
                   "module": "m", "weight": 40, "inputs": ["SLT-01"], "outputs": ["out"],
                   "inputs_digest": "a" * 64}],
        "modules": [{"id": "m", "version": "1.0.0"}],
        "assets": [{"key": "a-1"}],
        "slots": ["SLT-01"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a" * 64, "parent_digest": "", "revision": 0, "author": "ai"},
        "digest": "3f" * 32,
    }


def _inv() -> dict:
    return {
        "schema": "nf-can-build-inventory/1", "source": "v6-29",
        "packs": [],
        "modules": [{"id": "m", "version": "1.0.0", "provides": ["SLT-01"], "cost": 1}],
        "assets": [{"key": "a-1"}],
        "gates": [{"id": "g-1"}],
        "recipes": [{"id": "rcp", "version": "1.0.0", "digest": "b" * 64}],
        "budget": 5,
    }


# ---------------------------------------------------------------- Q1 builtin three forms from registry

def test_q1_builtin_forms_come_from_registry(core):
    reg = _ok(core, "form-list", {})
    assert reg["schema"] == "nf-delivery-form-registry/1"
    ids = [f["id"] for f in reg["forms"]]
    assert ids == ["cards", "longform", "qa"], ids
    assert reg["counts"] == {"forms": 3, "conflicts": 0, "invalid": 0}
    assert reg["registry_digest"] and len(reg["registry_digest"]) == 64
    for f in reg["forms"]:
        _jsonschema("nf-delivery-form", f)
        assert len(f["form_digest"]) == 64
        assert f["source"]["kind"] == "builtin"
        assert len(f["units"]) >= 3 and f["order"] and f["target_formats"] and f["checks"]
    # registry-derived, not enum: builtin fixture data equals source data after enrichment
    for name in ("longform", "cards", "qa"):
        raw = json.loads((DELIVERY_FORMS_DIR / f"{name}.json").read_text(encoding="utf-8"))
        assert raw["schema"] == "nf-delivery-form/1"
        show = _ok(core, "form-show", {"id": name})
        assert show["found"] is True
        assert show["form"]["form_digest"] == [f for f in reg["forms"] if f["id"] == name][0]["form_digest"]
        assert show["form"]["units"] == raw["units"]
    # CLI list is the same registry digest
    cli = _cli_ok("form", "list")
    assert cli["registry_digest"] == reg["registry_digest"]
    assert [s["id"] for s in cli["summaries"]] == ids


# ---------------------------------------------------------------- Q2 required / order / unknown / duplicate

def test_q2_generic_validator_required_order_unknown_duplicate(core):
    good = _ok(core, "form-check", {"id": "longform", "units": ["title", "lead", "body", "sources"], "formats": ["md", "html"]})
    _jsonschema("nf-delivery-form-check", good)
    assert good["passed"] is True and good["issues"] == [] and good["form_id"] == "longform"
    assert good["checked"] == ["required_units", "ordered_units", "target_formats_supported"]
    # object units with kind are accepted too
    good2 = _ok(core, "form-check", {"id": "longform", "delivery": {"units": [
        {"id": "title", "kind": "title"}, {"id": "lead"}, {"id": "body"}, {"id": "sources"}], "formats": ["md"]}})
    assert good2["passed"] is True and good2["check_digest"] == _ok(core, "form-check", {
        "id": "longform", "units": ["title", "lead", "body", "sources"], "formats": ["md"]})["check_digest"]
    # missing required units: issues point at unit + path + fix
    miss = _ok(core, "form-check", {"id": "longform", "units": ["title"], "formats": ["md"]})
    assert miss["passed"] is False
    codes = {i["code"] for i in miss["issues"]}
    assert "missing_required_unit" in codes
    by_unit = {i["unit_id"]: i for i in miss["issues"] if i["code"] == "missing_required_unit"}
    assert set(by_unit) == {"lead", "body", "sources"}
    for uid, it in by_unit.items():
        assert it["path"].endswith(uid) and it["fix"] and it["message"]
        assert set(it) == {"code", "path", "unit_id", "message", "fix"}
    # wrong order: out_of_order with unit + path + fix
    bad = _ok(core, "form-check", {"id": "longform", "units": ["lead", "title", "body", "sources"]})
    ooo = [i for i in bad["issues"] if i["code"] == "out_of_order"]
    assert ooo and ooo[0]["unit_id"] == "title" and ooo[0]["path"].startswith("$.units[") and ooo[0]["fix"]
    # unknown unit
    unk = _ok(core, "form-check", {"id": "longform", "units": ["title", "lead", "body", "sources", "appendix"]})
    assert any(i["code"] == "unknown_unit" and i["unit_id"] == "appendix" for i in unk["issues"])
    # duplicate exceeds max=1
    dup = _ok(core, "form-check", {"id": "longform", "units": ["title", "title", "lead", "body", "sources"]})
    assert any(i["code"] == "too_many_units" and i["unit_id"] == "title" for i in dup["issues"])
    # cards/qa use the same validator (no per-form branch)
    assert _ok(core, "form-check", {"id": "cards", "units": ["title", "cards", "sources"]})["passed"] is True
    qa_bad = _ok(core, "form-check", {"id": "qa", "units": ["title", "answers", "questions", "sources"]})
    assert any(i["code"] == "out_of_order" for i in qa_bad["issues"])
    # check digest recomputable
    body = dict(good); body.pop("check_digest")
    import hashlib
    canon = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    assert good["check_digest"] == hashlib.sha256(canon).hexdigest()


# ---------------------------------------------------------------- Q3 target formats whitelist

def test_q3_target_formats_whitelist(core):
    long = _ok(core, "form-show", {"id": "longform"})["form"]
    assert long["target_formats"] == ["md", "html", "docx", "pdf"]
    bad = _ok(core, "form-check", {"id": "longform", "units": ["title", "lead", "body", "sources"], "formats": ["md", "epub"]})
    f = [i for i in bad["issues"] if i["code"] == "format_not_allowed"]
    assert f and f[0]["path"] == "$.formats[1]" and "md" in f[0]["fix"]
    cards_bad = _ok(core, "form-check", {"id": "cards", "units": ["title", "cards", "sources"], "formats": ["docx"]})
    assert any(i["code"] == "format_not_allowed" for i in cards_bad["issues"])
    # form draft with unsupported target is rejected (schema enum)
    raw = json.loads((DELIVERY_FORMS_DIR / "longform.json").read_text(encoding="utf-8"))
    raw2 = copy.deepcopy(raw); raw2["id"] = "magic_form"; raw2["target_formats"] = ["md", "magic"]
    v = _ok(core, "form-validate", {"form": raw2})
    assert v["valid"] is False and any(i["code"] == "schema_invalid" for i in v["issues"])
    # not export-format alias: order target form enum / recipe.form untouched
    assert long["id"] != "md"


# ---------------------------------------------------------------- Q4 checks whitelist, no eval, same validator

def test_q4_checks_whitelist_and_generic_validator(core):
    raw = json.loads((DELIVERY_FORMS_DIR / "longform.json").read_text(encoding="utf-8"))
    bad = copy.deepcopy(raw); bad["id"] = "eval_form"; bad["checks"] = ["required_units", "shell_eval"]
    v = _ok(core, "form-validate", {"form": bad})
    assert v["valid"] is False
    assert any(i["code"] == "schema_invalid" for i in v["issues"])
    assert any(i["unit_id"] is None for i in v["issues"])
    # semantic mismatches are caught even when schema passes
    bad2 = copy.deepcopy(raw); bad2["id"] = "mismatch_form"; bad2["required_units"] = ["title"]
    v2 = _ok(core, "form-validate", {"form": bad2})
    assert v2["valid"] is False and any(i["code"] == "required_units_mismatch" for i in v2["issues"])
    bad3 = copy.deepcopy(raw); bad3["id"] = "order_form"; bad3["order"] = ["body", "title", "lead", "sources"]
    v3 = _ok(core, "form-validate", {"form": bad3})
    assert v3["valid"] is False and any(i["code"] == "order_mismatch" for i in v3["issues"])
    # all three builtin forms go through exactly the same check op/report schema
    for fid, units in (("longform", ["title", "lead", "body", "sources"]),
                       ("cards", ["title", "cards", "sources"]),
                       ("qa", ["title", "questions", "answers", "sources"])):
        rep = _ok(core, "form-check", {"id": fid, "units": units})
        _jsonschema("nf-delivery-form-check", rep)
        assert rep["passed"] is True
    # draft validate CLI works and returns digest
    p = _write(Path(_tmpdir()) / "brief.json", _short_brief())
    cli = _cli_ok("form", "validate", str(p))
    assert cli["valid"] is True and len(cli["form_digest"]) == 64


def _tmpdir() -> str:
    import tempfile
    return tempfile.mkdtemp(prefix="v629-")


# ---------------------------------------------------------------- Q5 fourth form pure data

def test_q5_fourth_form_is_data_only(core, tmp_path):
    root = tmp_path / "root"
    _put_form(root, "demo_pack", _short_brief())
    reg = _ok(core, "form-list", {"root": str(root)})
    assert reg["counts"]["forms"] == 4
    assert [f["id"] for f in reg["forms"]] == ["cards", "longform", "qa", "short_brief"]
    sf = [f for f in reg["forms"] if f["id"] == "short_brief"][0]
    _jsonschema("nf-delivery-form", sf)
    assert sf["source"]["kind"] == "domain-pack" and sf["source"]["pack_id"] == "demo_pack"
    assert sf["source"]["path"] == "forms/short_brief.json" and len(sf["source"]["file_digest"]) == 64
    # validator accepts the new form with zero core change
    ok = _ok(core, "form-check", {"root": str(root), "id": "short_brief",
                                  "units": ["title", "summary", "sources"], "formats": ["md"]})
    assert ok["passed"] is True and ok["form_id"] == "short_brief"
    bad = _ok(core, "form-check", {"root": str(root), "id": "short_brief", "units": ["title", "sources"]})
    assert any(i["code"] == "missing_required_unit" and i["unit_id"] == "summary" for i in bad["issues"])
    # CLI list/show/check see it through the same registry
    cli = _cli_ok("form", "list", "--root", str(root))
    assert [s["id"] for s in cli["summaries"]] == ["cards", "longform", "qa", "short_brief"]
    show = _cli_ok("form", "show", "--root", str(root), "short_brief")
    assert show["form"]["form_digest"] == sf["form_digest"]
    check = _cli_ok("form", "check", "--root", str(root), "--form", "short_brief",
                    "--formats", "md,html", "--units", str(_write(tmp_path / "u.json", ["title", "summary", "sources"])))
    assert check["passed"] is True
    # order can select the fourth form (CLI + registry archive)
    env = _cli_ok("order", "new", "--root", str(root), "--id", "po_v629-brief", "--title", "短简报单",
                  "--form", "short_brief", "--at", AT2)
    df = env["order"]["delivery_form"]
    assert df["id"] == "short_brief" and df["version"] == "1.0.0"
    assert df["form_digest"] == sf["form_digest"] and df["source"]["kind"] == "domain-pack"
    assert df["snapshot"]["id"] == "short_brief"
    _jsonschema("nf-production-order", env["order"])


# ---------------------------------------------------------------- Q6 registry merge / removal / not hardcoded

def test_q6_registry_merge_and_removal(core, tmp_path):
    root = tmp_path / "root"
    f = _put_form(root, "pack_a", _short_brief())
    reg1 = _ok(core, "form-list", {"root": str(root)})
    assert len(reg1["forms"]) == 4 and reg1["registry_digest"] != _ok(core, "form-list", {})["registry_digest"]
    f.unlink()
    reg2 = _ok(core, "form-list", {"root": str(root)})
    assert [x["id"] for x in reg2["forms"]] == ["cards", "longform", "qa"]
    assert reg2["registry_digest"] == _ok(core, "form-list", {})["registry_digest"]
    # unknown id after removal is rejected, not silently defaulted
    env = _call(core, "form-show", {"root": str(root), "id": "short_brief"})
    assert env["exit"] != 0 and env["error"]["code"] == "NF-DF-001"


# ---------------------------------------------------------------- Q7 conflicts / invalid data fail-closed

def test_q7_conflicts_and_invalid_do_not_pollute(core, tmp_path):
    root = tmp_path / "root"
    # (a) domain pack tries to shadow builtin longform with different content
    shadow = json.loads((DELIVERY_FORMS_DIR / "longform.json").read_text(encoding="utf-8"))
    shadow["title"] = "被覆盖的长文"
    _put_form(root, "evil_pack", shadow, "longform.json")
    reg = _ok(core, "form-list", {"root": str(root)})
    assert any(c["id"] == "longform" and c["kind"] == "builtin_conflict" for c in reg["conflicts"]), reg["conflicts"]
    assert "longform" not in [f["id"] for f in reg["forms"]]
    assert any(f["id"] == "cards" and f["source"]["kind"] == "builtin" for f in reg["forms"])
    e = _call(core, "form-show", {"root": str(root), "id": "longform"})
    assert e["exit"] != 0 and e["error"]["code"] == "NF-DF-004"
    e = _call(core, "order-new", {"root": str(root), "id": "po_v629-x1", "title": "冲突单", "at": AT2, "delivery_form": "longform"})
    assert e["exit"] != 0 and e["error"]["code"] == "NF-DF-004"
    # remove shadow → builtin returns
    (root / "domain_packs" / "installed" / "evil_pack" / "forms" / "longform.json").unlink()
    assert "longform" in [f["id"] for f in _ok(core, "form-list", {"root": str(root)})["forms"]]
    # (b) duplicate id across two domain packs with different digests
    a = _short_brief("1.0.0"); b = _short_brief("1.1.0"); b["title"] = "另一个"
    _put_form(root, "pack_a", a); _put_form(root, "pack_b", b)
    reg = _ok(core, "form-list", {"root": str(root)})
    c = [x for x in reg["conflicts"] if x["id"] == "short_brief"]
    assert c and c[0]["kind"] == "digest_conflict" and len(c[0]["sources"]) == 2
    assert "short_brief" not in [f["id"] for f in reg["forms"]]
    # (c) bad data: malformed JSON + schema-invalid form do not pollute builtins
    bad_dir = root / "domain_packs" / "installed" / "bad_pack" / "forms"; bad_dir.mkdir(parents=True, exist_ok=True)
    (bad_dir / "broken.json").write_text("{not json", encoding="utf-8")
    badf = _short_brief(); badf["id"] = "bad_checks"; badf["checks"] = ["eval"]
    _put_form(root, "bad_pack", badf)
    target_bad = _short_brief(); target_bad["id"] = "bad_target"; target_bad["target_formats"] = ["md", "magic"]
    _put_form(root, "bad_pack", target_bad)
    reg = _ok(core, "form-list", {"root": str(root)})
    invalid_ids = {iv.get("id") for iv in reg["invalid"]}
    assert "bad_checks" in invalid_ids and "bad_target" in invalid_ids
    assert any(iv.get("code") == "form_bad_json" for iv in reg["invalid"])
    assert [f["id"] for f in reg["forms"]] == ["cards", "longform", "qa"]
    # every-builtin still intact/schema-valid after bad data
    for f in reg["forms"]:
        _jsonschema("nf-delivery-form", f)
    # (d) same id duplicate from two sources even with same digest is still conflict
    _put_form(root, "pack_a", _short_brief("2.0.0"))
    _put_form(root, "pack_b", _short_brief("2.0.0"))
    reg = _ok(core, "form-list", {"root": str(root)})
    kinds = {c["id"]: c["kind"] for c in reg["conflicts"]}
    assert kinds.get("short_brief") == "duplicate_id"


# ---------------------------------------------------------------- Q8 production order must select registered form

def test_q8_order_requires_registered_delivery_form(core, tmp_path):
    root = tmp_path / "root"; root.mkdir()
    # CLI missing --form is rejected with NF-DF-007 and writes nothing
    e = _cli("order", "new", "--root", str(root), "--id", "po_v629-miss", "--title", "缺形态", "--at", AT2)
    env = e.envelope()
    assert env["exit"] != 0 and env["error"]["code"] == "NF-DF-007"
    assert not (root / "orders" / "po_v629-miss.json").exists()
    # CLI unknown form is rejected with NF-DF-001
    e = _cli("order", "new", "--root", str(root), "--id", "po_v629-unk", "--title", "未知", "--form", "nope", "--at", AT2)
    env = e.envelope()
    assert env["exit"] != 0 and env["error"]["code"] == "NF-DF-001"
    # wrong version rejected
    e = _cli("order", "new", "--root", str(root), "--id", "po_v629-ver", "--title", "版本", "--form", "longform", "--form-version", "9.9.9", "--at", AT2)
    assert e.envelope()["error"]["code"] == "NF-DF-002"
    # valid selection archives id/version/form_digest/source/snapshot
    out = _cli_ok("order", "new", "--root", str(root), "--id", "po_v629-ok", "--title", "长文单",
                  "--form", "longform", "--at", AT2, "--actor", "tester")
    order = out["order"]
    _jsonschema("nf-production-order", order)
    df = order["delivery_form"]
    assert df["id"] == "longform" and df["version"] == "1.0.0" and df["title"]
    assert df["source"]["kind"] == "builtin" and df["snapshot"]["units"]
    expect = _ok(core, "form-show", {"id": "longform"})["form"]
    assert df["form_digest"] == expect["form_digest"] and df["snapshot"]["form_digest"] == expect["form_digest"]
    shown = _cli_ok("order", "show", "--root", str(root), "po_v629-ok")
    chk = _cli_ok("order", "check", "--root", str(root), "po_v629-ok")
    assert chk["valid"] is True and chk["delivery_form"]["present"] is True and chk["delivery_form"]["legacy"] is False
    assert chk["delivery_form"]["id"] == "longform" and chk["delivery_form"]["form_digest"] == expect["form_digest"]
    # editing delivery_form directly is refused (no silent switch)
    patch = tmp_path / "patch.json"; patch.write_text(json.dumps({"delivery_form": "cards"}), encoding="utf-8")
    e = _cli("order", "edit", "po_v629-ok", "--root", str(root), "--from", str(patch))
    assert e.envelope()["exit"] != 0
    # explicit legacy order still readable/checkable and labelled legacy
    leg = _cli_ok("order", "new", "--root", str(root), "--id", "po_v629-legacy", "--title", "旧式单", "--legacy", "--at", AT2)
    assert "delivery_form" not in leg["order"]
    lc = _cli_ok("order", "check", "--root", str(root), "po_v629-legacy")
    assert lc["valid"] is True and lc["delivery_form"]["legacy"] is True and lc["delivery_form"]["present"] is False
    # core-order level also rejects missing form (no attrs path)
    env = _call(core, "order-new", {"id": "po_v629-core", "title": "x", "at": AT2})
    assert env["exit"] != 0 and env["error"]["code"] == "NF-DF-007"
    # old pre-V6-29 order JSON (no delivery_form field) still validates invariants
    old = copy.deepcopy(order); old.pop("delivery_form")
    oc = _ok(core, "order-check", {"order": old})
    assert oc["valid"] is True and oc["delivery_form"]["legacy"] is True
    # tampered archived digest → order check invalid
    bad = copy.deepcopy(order); bad["delivery_form"]["form_digest"] = "f" * 64
    bc = _call(core, "order-check", {"order": bad})
    assert bc["result"]["valid"] is False and any("delivery_form" in i["path"] for i in bc["result"]["issues"])


# ---------------------------------------------------------------- Q9 archive/version: old order never silently changes

def test_q9_order_archive_survives_form_upgrade_and_uninstall(core, tmp_path):
    root = tmp_path / "root"
    _put_form(root, "brief_pack", _short_brief("1.0.0"))
    pf = _write(tmp_path / "arch-patch.json", _patch())
    out = _cli_ok("order", "new", "--root", str(root), "--id", "po_v629-arch", "--title", "归档单",
                  "--form", "short_brief", "--from", str(pf), "--at", AT2)
    order = out["order"]; df = order["delivery_form"]
    d1 = df["form_digest"]; assert df["version"] == "1.0.0"
    # upgrade domain pack form to a new version with a new required unit
    v2 = _short_brief("1.1.0")
    v2["units"].append({"id": "appendix", "kind": "appendix", "required": True, "order": 4, "min": 1})
    v2["required_units"].append("appendix"); v2["order"].append("appendix")
    _put_form(root, "brief_pack", v2)
    reg = _ok(core, "form-list", {"root": str(root)})
    cur = [f for f in reg["forms"] if f["id"] == "short_brief"][0]
    assert cur["version"] == "1.1.0" and cur["form_digest"] != d1
    # old order unchanged on disk
    saved = json.loads((root / "orders" / "po_v629-arch.json").read_text(encoding="utf-8"))
    assert saved["delivery_form"]["form_digest"] == d1 and saved["delivery_form"]["version"] == "1.0.0"
    assert saved["delivery_form"]["snapshot"]["required_units"] == ["title", "summary", "sources"]
    chk = _cli_ok("order", "check", "--root", str(root), "po_v629-arch")
    assert chk["valid"] is True and chk["delivery_form"]["form_digest"] == d1
    # registry check by explicit old version still resolves v1 (domain pack now only has v2 file, so old version needs snapshot)
    # uninstall the whole domain pack: old order still valid & buildable via archived snapshot
    import shutil
    shutil.rmtree(root / "domain_packs" / "installed" / "brief_pack")
    reg = _ok(core, "form-list", {"root": str(root)})
    assert "short_brief" not in [f["id"] for f in reg["forms"]]
    chk2 = _cli_ok("order", "check", "--root", str(root), "po_v629-arch")
    assert chk2["valid"] is True
    plan = _write(tmp_path / "plan.json", _plan()); invf = _write(tmp_path / "inv.json", _inv())
    delf = _write(tmp_path / "delivery.json", {"units": ["title", "summary", "sources"], "formats": ["md"]})
    cb = _cli_ok("order", "can-build", "po_v629-arch", "--root", str(root), "--plan", str(plan),
                 "--inventory", str(invf), "--delivery", str(delf))
    _jsonschema("nf-can-build", cb)
    assert cb["verdict"] == "can_build" and cb["delivery_form"]["passed"] is True
    assert cb["delivery_form"]["form_digest"] == d1 and cb["delivery_form"]["archived"] is True
    # new order can no longer select the uninstalled form
    e = _cli("order", "new", "--root", str(root), "--id", "po_v629-new", "--title", "x", "--form", "short_brief")
    assert e.envelope()["error"]["code"] == "NF-DF-001"


# ---------------------------------------------------------------- Q10 preflight form blockers

def test_q10_preflight_blocks_and_then_passes(core, tmp_path):
    root = tmp_path / "root"
    order = _ok(core, "order-new", {"root": str(root), "id": "po_v629-pre", "title": "预检单", "at": AT,
                                    "delivery_form": "longform", "patch": _patch()})["order"]
    plan, inv = _plan(), _inv()

    def cb(delivery=None, order_doc=None):
        req = {"root": str(root), "order": order_doc or order, "plan": plan, "inventory": inv}
        if delivery is not None:
            req["delivery"] = delivery
        out = _ok(core, "order-can-build", req)
        _jsonschema("nf-can-build", out)
        return out

    # no delivery evidence → blocker + cannot_build (fail closed)
    out = cb()
    assert out["verdict"] == "cannot_build" and out["witness"] is None
    bs = [b for b in out["blockers"] if b["kind"] == "delivery_form"]
    assert bs and bs[0]["reason_code"] == "delivery_form_missing" and bs[0]["fix_options"]
    assert out["delivery_form"]["state"] == "missing" and out["delivery_form"]["blocking"] is True
    assert any(r["kind"] == "delivery_form" and r["status"] == "unmet" for r in out["requirements"])
    # missing required unit → blocker with path/unit/fix; each issue gets a blocker
    out = cb({"units": ["title", "lead", "sources"], "formats": ["md"]})
    assert out["verdict"] == "cannot_build"
    bs = [b for b in out["blockers"] if b["kind"] == "delivery_form"]
    assert any(b["reason_code"] == "missing_required_unit" and "unit=body" in b["message"] for b in bs)
    isu = out["delivery_form"]["issues"]
    assert isu and isu[0]["code"] == "missing_required_unit" and isu[0]["unit_id"] == "body"
    assert isu[0]["path"] == "$.units.body" and isu[0]["fix"]
    assert out["delivery_form"]["state"] == "violations" and out["delivery_form"]["passed"] is False
    # wrong order → out_of_order blocker
    out = cb({"units": ["lead", "title", "body", "sources"]})
    assert out["verdict"] == "cannot_build"
    assert any(b["kind"] == "delivery_form" and b["reason_code"] == "out_of_order" for b in out["blockers"])
    # format not allowed → format_not_allowed blocker
    out = cb({"units": ["title", "lead", "body", "sources"], "formats": ["md", "epub"]})
    assert out["verdict"] == "cannot_build"
    assert any(b["kind"] == "delivery_form" and b["reason_code"] == "format_not_allowed" for b in out["blockers"])
    # fixed → can_build; form requirement met; baseline healthy
    out = cb({"units": ["title", "lead", "body", "sources"], "formats": ["md", "html"]})
    assert out["verdict"] == "can_build" and out["witness"] is not None
    assert out["delivery_form"]["state"] == "passed" and out["delivery_form"]["passed"] is True
    assert out["delivery_form"]["blocking"] is False and out["delivery_form"]["check_digest"]
    assert [r for r in out["requirements"] if r["id"] == "req:delivery_form"][0]["status"] == "met"
    assert not any(b["kind"] == "delivery_form" for b in out["blockers"])
    # digest covers delivery summary: changing delivery changes can_build_digest deterministically
    out2 = cb({"units": ["title", "lead", "body", "sources"]})
    assert out2["can_build_digest"] != out["can_build_digest"]
    assert cb({"units": ["title", "lead", "body", "sources"], "formats": ["md", "html"]})["can_build_digest"] == out["can_build_digest"]
    # legacy order with no form and no delivery: report untouched, no delivery_form key, legacy digest preserved
    leg = _ok(core, "order-new", {"id": "po_v629-leg2", "title": "旧式", "at": AT, "legacy": True, "patch": _patch()})["order"]
    lout = cb(order_doc=leg)
    assert "delivery_form" not in lout and lout["verdict"] == "can_build"
    # legacy order + delivery ignored but reported legacy, still not falsely blocking via form
    lout2 = cb({"units": []}, order_doc=leg)
    assert lout2["delivery_form"]["legacy"] is True and lout2["delivery_form"]["state"] == "legacy_without_form"
    assert lout2["verdict"] == "can_build"
    # tampered archived snapshot/digest: order-check invalid and can-build refuses (fail-closed, not silent pass)
    bad = copy.deepcopy(order); bad["delivery_form"]["form_digest"] = "e" * 64
    bc = _call(core, "order-check", {"order": bad})
    assert bc["result"]["valid"] is False and any("delivery_form" in i["path"] for i in bc["result"]["issues"])
    be = _call(core, "order-can-build", {"root": str(root), "order": bad, "plan": plan, "inventory": inv, "delivery": {"units": []}})
    assert be["exit"] != 0 and be["error"]["code"] == "NF-ORD-001"


# ---------------------------------------------------------------- Q11 not confused with recipe.form / point-unit / export

def test_q11_not_reused_for_recipe_or_point_units():
    recipe_schema = json.loads((SCHEMA_DIR / "nf-recipe.schema.json").read_text(encoding="utf-8"))
    text = json.dumps(recipe_schema)
    for x in ("longform", "report", "tutorial", "qa", "cards", "script", "paper", "other"):
        assert x in text
    # domain form ids differ from point view form ids; point-unit schemas untouched
    reg = json.loads(subprocess.run([str(_core_path()), "form-list", "--in", "-"], input=b"{}",
                                    stdout=subprocess.PIPE, timeout=60).stdout.decode("utf-8"))["result"]
    ids = {f["id"] for f in reg["forms"]}
    assert ids == {"cards", "longform", "qa"}
    assert "card" not in ids  # point-unit view uses 'card' singular; registry uses 'cards' — distinct id spaces
    pt_schema = json.loads((SCHEMA_DIR / "nf-point-unit.schema.json").read_text(encoding="utf-8"))
    assert "delivery_form" not in json.dumps(pt_schema)
    # order target.form still accepts recipe semantic enums (not validated against registry)
    assert "form" in json.dumps(json.loads((SCHEMA_DIR / "nf-production-order.schema.json").read_text(encoding="utf-8")))


def _core_path() -> Path:
    for rel in ("release", "debug"):
        p = REPO / "app" / "core" / "target" / rel / ("nf-app-core.exe" if __import__("os").name == "nt" else "nf-app-core")
        if p.is_file():
            return p
    raise AssertionError("core binary missing")


# ---------------------------------------------------------------- Q12 source traceability + catalog metadata

def test_q12_domain_pack_source_and_catalog_trace(core, tmp_path):
    root = tmp_path / "root"
    _put_form(root, "trace_pack", _short_brief())
    _write(root / "domain_packs" / "catalog.json", {"entries": [{
        "pack_id": "trace_pack", "version": "2.3.4", "title": "追踪域包", "digest": "c" * 64,
        "installed_at": AT}]})
    reg = _ok(core, "form-list", {"root": str(root)})
    f = [x for x in reg["forms"] if x["id"] == "short_brief"][0]
    assert f["source"]["pack_id"] == "trace_pack" and f["source"]["pack_version"] == "2.3.4"
    assert f["source"]["pack_digest"] == "c" * 64 and f["source"]["path"] == "forms/short_brief.json"
    # form digest stable across roots/packs (content-addressed, source-independent)
    root2 = tmp_path / "root2"; _put_form(root2, "other_pack", _short_brief())
    reg2 = _ok(core, "form-list", {"root": str(root2)})
    f2 = [x for x in reg2["forms"] if x["id"] == "short_brief"][0]
    assert f2["form_digest"] == f["form_digest"] and f2["source"]["pack_id"] == "other_pack"
    # builtin file digest is deterministic; builtin form digest recomputable from raw fixture
    import hashlib
    raw = json.loads((DELIVERY_FORMS_DIR / "longform.json").read_text(encoding="utf-8"))
    canon = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    builtin = _ok(core, "form-show", {"id": "longform"})["form"]
    assert builtin["form_digest"] == hashlib.sha256(canon).hexdigest()


# ---------------------------------------------------------------- Q13 permissions / capability / no eval

def test_q13_form_ops_are_readonly_capabilities_and_no_eval(core):
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    by_name = {t["name"]: t for t in tools.get("ops", [])}
    for op in ("form-list", "form-show", "form-validate", "form-check"):
        assert op in by_name, f"{op} 未进 nf-tools.json（跑 scripts/nf_capabilities.py --write）"
        assert by_name[op].get("side_effect") == "none", by_name[op]
        assert by_name[op].get("request_fields"), f"{op} request_fields 空"
    # capability registry: read entries require no consent
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    ents = {e["name"]: e for e in reg["entries"]}
    for op in ("form-list", "form-show", "form-validate", "form-check"):
        e = ents[op]
        assert e["annotations"]["readOnlyHint"] is True
        assert e["consent_required"] is False
        assert e["input_schema"].get("additionalProperties") is False
    # MCP capability tools projection: same registry_digest, typed inputSchema, no write-only consent text
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    assert mcp["registry_digest"] == reg["registry_digest"]
    by_mcp = {t["name"]: t for t in mcp["tools"]}
    for op in ("form-list", "form-show", "form-validate", "form-check"):
        assert by_mcp[op]["inputSchema"] == ents[op]["input_schema"]
        assert by_mcp[op]["annotations"]["readOnlyHint"] is True
        assert "consent" not in by_mcp[op]["description"]
    # order-new / order-can-build capability input schemas expose the V6-29 fields (MCP can pass them)
    for k in ("root", "delivery_form", "legacy"):
        assert k in ents["order-new"]["input_schema"]["properties"], k
    for k in ("root", "delivery"):
        assert k in ents["order-can-build"]["input_schema"]["properties"], k
    # TUI catalogue exposes same entries
    tui_src = (REPO / "tui" / "_capability_catalog.py").read_text(encoding="utf-8")
    for op in ("form-list", "form-show", "form-validate", "form-check"):
        assert op in tui_src
    # no form-register/write op exists: forms only enter via data files / consented package installs
    # V6-34 增加了 form-template-* / form-sample-*（模板/样例读写 op，均不是 form 注册/写形态本身）；放行这些前缀，form 注册写 op 仍不存在
    _allowed_form_ops = {"form-list", "form-show", "form-validate", "form-check",
                         "form-template-list", "form-template-show", "form-template-validate", "form-template-start",
                         "form-sample-list", "form-sample-show", "form-sample-validate", "form-sample-verify",
                         "form-sample-open", "form-sample-export",
                         "form-a11y-list", "form-a11y-verify", "form-consistency-check", "form-consistency-receipts",
                         "form-consistency-show", "form-pack-list", "form-pack-verify"}
    assert not any(n.startswith("form-") and n not in _allowed_form_ops for n in ents)
    # no eval / script execution in form contract: unknown check rejected and no shell side effect
    evil = _short_brief(); evil["id"] = "evil"; evil["checks"] = ["required_units", "exec:calc"]
    p = _write(Path(_tmpdir()) / "evil.json", evil)
    env = _cli("form", "validate", str(p)).envelope()
    assert env["exit"] == 0 and env["result"]["valid"] is False
    # read ops don't need consent / confirm: CLI check without --confirm works
    rep = _ok(core, "form-check", {"id": "qa", "units": ["title", "questions", "answers", "sources"]})
    assert rep["passed"] is True


# ---------------------------------------------------------------- Q14 studio static surface (honest partial)

def test_q14_studio_delivery_form_surface_static():
    root = REPO / "app" / "windows" / "src"
    candidates = list(root.rglob("*DeliveryForm*")) + list(root.rglob("*FormRegistry*"))
    text = ""
    for p in candidates:
        if p.is_file():
            text += p.read_text(encoding="utf-8", errors="replace")
    # static contract: page lists registry entries, requires selection, surfaces issues; marked as static/not UI-run
    assert candidates, "Studio 静态形态注册表面未找到（V6-29 S4 未落）"
    for needle in ("form-list", "delivery_form", "AccessKey", "AutomationProperties"):
        assert needle in text, f"Studio 静态面缺 {needle}"
    assert "NF-DF-" in text or "issues" in text


# ---------------------------------------------------------------- performance budget

def test_performance_registry_and_validator(core):
    _perf_env = perf_gate.preflight()
    perf_results: list = []
    def p95(xs):
        xs = sorted(xs); return xs[max(0, int(len(xs) * 0.95) - 1)]
    times_list = []
    for _ in range(30):
        t0 = time.perf_counter(); _ok(core, "form-list", {}); times_list.append((time.perf_counter() - t0) * 1000)
    good = {"id": "longform", "units": ["title", "lead", "body", "sources"], "formats": ["md", "html"]}
    times_check = []
    for _ in range(30):
        t0 = time.perf_counter(); _ok(core, "form-check", good); times_check.append((time.perf_counter() - t0) * 1000)
    perf_results.append(perf_gate.check_samples("v6_29_e2e.p95_times_list.p95", budget_ms=100.0, metric="p95", samples_ms=[(p95(times_list))], environment=_perf_env))
    perf_results.append(perf_gate.check_samples("v6_29_e2e.p95_times_check.p95", budget_ms=100.0, metric="p95", samples_ms=[(p95(times_check))], environment=_perf_env))
    print(f"[perf] form-list p95={p95(times_list):.1f}ms form-check p95={p95(times_check):.1f}ms")
    perf_gate.enforce(perf_results)
