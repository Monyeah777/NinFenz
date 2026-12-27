"""V6-34 形态模板与样例：S1–S5 验收（14 道 + 域包带模板 + 版本/复制隔离/权限/性能）。

运行：python -m pytest app/tests/test_v6_34_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import jsonschema
import pytest

import perf_gate

from conftest import REPO, run_cli_inprocess as run_cli

AT = "2026-12-17T16:30:00+08:00"
AT2 = "2026-12-17T16:31:00+08:00"
SCHEMA_DIR = REPO / "app" / "schema"
TEMPLATES_DIR = REPO / "app" / "fixtures" / "form-templates"
SAMPLES_DIR = REPO / "app" / "fixtures" / "form-samples"
BUILTIN_TEMPLATES = ["tmpl_longform_start", "tmpl_cards_start", "tmpl_qa_start"]
BUILTIN_SAMPLES = ["sample_longform_cost_brief", "sample_cards_cost_cards", "sample_qa_cost_faq"]
READ_OPS = ["form-template-list", "form-template-show", "form-template-validate", "form-sample-list",
            "form-sample-show", "form-sample-validate", "form-sample-verify"]
WRITE_OPS = ["form-template-start", "form-sample-open", "form-sample-export"]


def _canon(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _digest(o) -> str:
    return hashlib.sha256(_canon(o)).hexdigest()


def _sha_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _jsonschema(name: str, doc: dict) -> None:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} schema 不合法: {[e.message for e in errs]}"


def _call(core: Path, op: str, req: dict) -> dict:
    import subprocess
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=180, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0, env
    return env["result"]


def _cli(*args: str, stdin: bytes | None = None):
    return run_cli("--json", *args, stdin=stdin)


def _cli_ok(*args: str, stdin: bytes | None = None) -> dict:
    env = _cli(*args, stdin=stdin).envelope()
    assert env["exit"] == 0, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = _cli(*args).envelope()
    assert env["exit"] != 0, env
    assert env["error"]["code"] and env["error"]["message"] and env["error"]["fix"]
    return env["error"]


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def _fixture(name: str) -> dict:
    return json.loads((TEMPLATES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _sample_fixture(name: str) -> dict:
    return json.loads((SAMPLES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _all_issues_valid(issues: list) -> None:
    for it in issues:
        assert it.get("code") and it.get("path") and it.get("message") and it.get("fix"), it


def _form_doc(form_id: str, title: str = "简报", version: str = "1.0.0") -> dict:
    return {
        "schema": "nf-delivery-form/1", "id": form_id, "title": title, "version": version,
        "units": [
            {"id": "title", "kind": "title", "required": True, "order": 1, "min": 1, "max": 1},
            {"id": "summary", "kind": "summary", "required": True, "order": 2, "min": 1},
            {"id": "sources", "kind": "claim_refs", "required": True, "order": 3, "min": 1},
        ],
        "required_units": ["title", "summary", "sources"],
        "order": ["title", "summary", "sources"],
        "target_formats": ["md"], "checks": ["required_units", "ordered_units", "target_formats_supported"],
    }


def _install_pack(core: Path, root: Path, pack: str, form_id: str, *, with_template: bool = True,
                  with_sample: bool = True, template_version: str = "1.0.0", title_suffix: str = "",
                  pack_version: str = "2.0.0", pack_digest: str = "c" * 64) -> dict:
    """在域包 installed 落点构造：新 form + (可选)模板 + (可选)真实样例。全部数据文件，不改核心。"""
    inst = root / "domain_packs" / "installed" / pack
    form = _form_doc(form_id)
    fdig = _digest(form)
    _write(inst / "forms" / f"{form_id}.json", form)
    out = {"form": form, "form_digest": fdig, "pack": pack, "root": root}
    if not with_template:
        _catalog_put(root, pack, pack_version, pack_digest, title=f"{pack} 域包")
        return out
    tmpl_id = f"tmpl_{form_id}_start"
    md = (f"# {form_id} {title_suffix}\n\n## 摘要\n\n这是域包 {pack} 自带的完整样例文档，用来验证新形态可带模板与样例。\n\n"
          f"## 来源\n\n- [1] 域包 {pack} 自述材料。\n")
    md = md.encode("utf-8").decode("utf-8")
    input_digest = hashlib.sha256(md.encode("utf-8")).hexdigest()
    recipe_id = f"rcp-{form_id.replace('_', '-')}"
    recipe_desc = {"schema": "nf-recipe-descriptor/1", "id": recipe_id, "version": "1.0.0",
                   "title": f"{form_id} 做法", "form": "longform"}
    recipe_digest = _digest(recipe_desc)
    targeted = [{"form": "longform", "format": "md", "profile": "default", "required": True}]
    tmpl = {
        "schema": "nf-form-template/1", "id": tmpl_id, "version": template_version,
        "form_id": form_id, "form_version": "1.0.0", "form_digest": fdig,
        "title": f"{form_id} 起步模板{title_suffix}", "description": "域包自带的新形态模板",
        "units": [
            {"unit_id": "title", "prompt": "点明简报主题", "required": True},
            {"unit_id": "summary", "prompt": "三句以内给出结论与关键数字", "required": True},
            {"unit_id": "sources", "prompt": "列出来源，标编号", "required": True},
        ],
        "starter": {
            "title": f"{form_id} 起手单{title_suffix}", "intent": "验证新形态可带模板并以此开单",
            "recipe_id": recipe_id, "recipe_version": "1.0.0", "recipe_digest": recipe_digest,
            "inputs": [{"slot": "SLT-01", "uri": f"sample://{pack}/{form_id}.md", "digest": input_digest, "kind": "file"}],
            "gates": [{"id": "gate_sources_present", "mode": "block"}],
            "targets": targeted, "target_formats": ["md"], "tags": [form_id, "starter"],
        },
    }
    tmpl["template_digest"] = _digest(tmpl)
    _write(inst / "templates" / f"{tmpl_id}.json", tmpl)
    out.update({"template": tmpl, "template_digest": tmpl["template_digest"], "tmpl_id": tmpl_id,
                "md": md, "recipe_id": recipe_id, "recipe_digest": recipe_digest,
                "recipe_descriptor": recipe_desc, "input_digest": input_digest})
    if not with_sample:
        _catalog_put(root, pack, pack_version, pack_digest, title=f"{pack} 域包")
        return out
    order_id = "po_sample-" + form_id.replace("_", "-")
    order = _ok(core, "order-new", {
        "root": str(root), "id": order_id, "title": f"{form_id} 样例单{title_suffix}", "at": AT, "actor": "tester",
        "delivery_form": form_id,
        "patch": {"intent": "域包新形态完整样例", "recipe": {"id": recipe_id, "version": "1.0.0", "digest": recipe_digest},
                  "inputs": tmpl["starter"]["inputs"], "gates": tmpl["starter"]["gates"], "targets": targeted, "tags": [form_id]},
    })["order"]
    order["form_origin"] = {
        "kind": "form_template_start", "template_id": tmpl_id, "template_version": template_version,
        "template_digest": tmpl["template_digest"], "form_id": form_id, "form_version": "1.0.0",
        "form_digest": fdig, "at": AT, "by": "tester", "source": {"kind": "domain-pack", "pack_id": pack},
    }
    base = _sample_fixture("sample_cards_cost_cards")
    plan = copy.deepcopy(base["build"]["plan"])
    inv = copy.deepcopy(base["build"]["inventory"])
    inv["recipes"] = [{"id": recipe_id, "version": "1.0.0", "digest": recipe_digest}]
    inv["source"] = f"v6-34-domain-pack:{pack}"
    delivery = {"units": ["title", "summary", "sources"], "formats": ["md"]}
    sample_id = f"sample_{form_id}_basic"
    sample = {
        "schema": "nf-form-sample/1", "id": sample_id, "form_id": form_id, "form_version": "1.0.0",
        "form_digest": fdig, "template_id": tmpl_id, "template_digest": tmpl["template_digest"],
        "title": f"{form_id} 完整样例{title_suffix}", "order_id": order_id, "order": order,
        "document": {"title": f"{form_id} 样例文档", "markdown": md},
        "build": {"plan": plan, "inventory": inv, "delivery": delivery, "recipe_descriptor": recipe_desc},
        "expected": {"schema": "nf-form-sample-expect/1", "form_check": "passed", "can_build": True,
                     "export_formats": ["md"], "outputs": [{"format": "md", "name": "result.md",
                     "sha256": input_digest, "bytes": len(md.encode("utf-8"))}]},
    }
    sample["sample_digest"] = _digest(sample)
    _write(inst / "samples" / f"{sample_id}.json", sample)
    _catalog_put(root, pack, pack_version, pack_digest, title=f"{pack} 域包")
    out.update({"sample": sample, "sample_id": sample_id, "order_id": order_id})
    return out


def _catalog_put(root: Path, pack: str, version: str, digest: str, title: str = "") -> None:
    cp = root / "domain_packs" / "catalog.json"
    doc = {"entries": []}
    if cp.is_file():
        doc = json.loads(cp.read_text(encoding="utf-8"))
    entries = [e for e in doc.get("entries", []) if e.get("pack_id") != pack]
    entries.append({"pack_id": pack, "version": version, "title": title, "digest": digest, "installed_at": AT})
    doc["entries"] = entries
    _write(cp, doc)


# ---------------------------------------------------------------- Q1 template schema & validation

def test_q1_template_schema_and_validate(core, tmp_path):
    _jsonschema("nf-form-template", _fixture("tmpl_cards_start"))
    reg = _ok(core, "form-template-list", {})
    assert reg["schema"] == "nf-form-template-registry/1" and reg["counts"] == {"templates": 3, "conflicts": 0, "invalid": 0}
    for t in reg["templates"]:
        _jsonschema("nf-form-template", t)
        body = copy.deepcopy(t); body.pop("source"); body.pop("template_digest")
        assert _digest(body) == t["template_digest"]
        v = _ok(core, "form-template-validate", {"template": t})
        assert v["valid"] is True and v["issues"] == [] and v["template_digest"] == t["template_digest"]
    # 只读逐项语义：未知 form / 错 digest / 坏 unit / 缺必填 unit / 错顺序 / 未知格式 / 缺 starter
    good = _fixture("tmpl_cards_start")
    cases = {}
    c = copy.deepcopy(good); c["form_id"] = "ghost_form"; c.pop("template_digest"); cases["unknown_form"] = c
    c = copy.deepcopy(good); c["form_digest"] = "0" * 64; c.pop("template_digest"); cases["form_digest_mismatch"] = c
    c = copy.deepcopy(good); c["units"][1]["unit_id"] = "appendix"; c.pop("template_digest"); cases["unknown_unit"] = c
    c = copy.deepcopy(good); c["units"] = [c["units"][0], c["units"][2]]; c.pop("template_digest"); cases["missing_required_unit"] = c
    c = copy.deepcopy(good); c["units"] = [c["units"][0], c["units"][2], c["units"][1]]; c.pop("template_digest"); cases["unit_order_mismatch"] = c
    c = copy.deepcopy(good); c["starter"]["target_formats"] = ["docx"]; c.pop("template_digest"); cases["format_not_allowed"] = c
    c = copy.deepcopy(good); c.pop("starter"); c.pop("template_digest"); cases["schema_invalid"] = c
    c = copy.deepcopy(good); c["form_version"] = "9.9.9"; c.pop("template_digest"); cases["form_version_mismatch"] = c
    for expect, doc in cases.items():
        v = _ok(core, "form-template-validate", {"template": doc})
        assert v["valid"] is False, expect
        _all_issues_valid(v["issues"])
        assert any(i["code"] == expect for i in v["issues"]), (expect, v["issues"])
    # wrong unit required flag -> unit_required_mismatch
    c = copy.deepcopy(good); c["units"][0]["required"] = False; c.pop("template_digest")
    v = _ok(core, "form-template-validate", {"template": c}); assert any(i["code"] == "unit_required_mismatch" for i in v["issues"])
    # digest tamper -> digest_mismatch
    c = copy.deepcopy(good); c["template_digest"] = "f" * 64
    v = _ok(core, "form-template-validate", {"template": c}); assert any(i["code"] == "digest_mismatch" for i in v["issues"])
    # CLI validate on file and stdin
    p = _write(tmp_path / "t.json", good)
    cli = _cli_ok("form-template", "validate", str(p))
    assert cli["valid"] is True and cli["template_digest"] == good["template_digest"]
    bad = _write(tmp_path / "bad.json", cases["unknown_unit"])
    cli_bad = _cli_ok("form-template", "validate", str(bad))
    assert cli_bad["valid"] is False and cli_bad["issues"][0]["fix"]


# ---------------------------------------------------------------- Q2 sample schema & registry alignment

def test_q2_sample_schema_validate_and_digest(core, tmp_path):
    for name in BUILTIN_SAMPLES:
        s = _sample_fixture(name)
        _jsonschema("nf-form-sample", s)
        body = copy.deepcopy(s); body.pop("sample_digest")
        assert _digest(body) == s["sample_digest"]
        v = _ok(core, "form-sample-validate", {"sample": s})
        assert v["valid"] is True and v["issues"] == [], (name, v["issues"])
        assert v["sample_digest"] == s["sample_digest"]
    # sample references template/form consistent
    good = _sample_fixture("sample_cards_cost_cards")
    v = _ok(core, "form-sample-validate", {"sample": good})
    assert v["valid"] is True
    # unknown form / template digest mismatch / wrong form / bad order / bad expected
    c = copy.deepcopy(good); c["form_id"] = "ghost"; c.pop("sample_digest")
    v = _ok(core, "form-sample-validate", {"sample": c}); assert v["valid"] is False and any(i["code"] == "unknown_form" for i in v["issues"])
    c = copy.deepcopy(good); c["template_digest"] = "f" * 64; c.pop("sample_digest")
    v = _ok(core, "form-sample-validate", {"sample": c}); assert any(i["code"] == "template_digest_mismatch" for i in v["issues"])
    c = copy.deepcopy(good); c["expected"]["export_formats"] = ["html", "md"]; c.pop("sample_digest")
    v = _ok(core, "form-sample-validate", {"sample": c}); assert any(i["code"] == "delivery_formats_mismatch" for i in v["issues"])
    c = copy.deepcopy(good); c["order"]["title"] = "改标题但不重算"
    # order still invariant-valid, but the declared sample_digest no longer matches -> digest mismatch is caught
    v = _ok(core, "form-sample-validate", {"sample": c}); assert any(i["code"] == "digest_mismatch" for i in v["issues"])
    c = copy.deepcopy(good); c["order"]["delivery_form"]["form_digest"] = "e" * 64; c.pop("sample_digest")
    v = _ok(core, "form-sample-validate", {"sample": c})
    assert v["valid"] is False and any("delivery_form" in i["path"] or i["code"] == "order_invalid" for i in v["issues"])
    c = copy.deepcopy(good); c["order"]["form_origin"]["template_digest"] = "d" * 64; c.pop("sample_digest")
    v = _ok(core, "form-sample-validate", {"sample": c}); assert any(i["code"] == "form_origin_mismatch" for i in v["issues"])
    c = copy.deepcopy(good); c["expected"]["form_check"] = "failed"; c.pop("sample_digest")
    v = _ok(core, "form-sample-validate", {"sample": c}); assert v["valid"] is False and any(i["code"] == "schema_invalid" for i in v["issues"])
    # document binding: change markdown without updating input digest -> document_not_bound
    c = copy.deepcopy(good); c["document"]["markdown"] += "\n追加"; c.pop("sample_digest")
    v = _ok(core, "form-sample-validate", {"sample": c}); assert any(i["code"] == "document_not_bound" for i in v["issues"])
    # CLI validate
    p = _write(tmp_path / "s.json", good)
    cli = _cli_ok("form-sample", "validate", str(p))
    assert cli["valid"] is True and cli["sample_digest"] == good["sample_digest"]


# ---------------------------------------------------------------- Q3 builtin three forms coverage

def test_q3_builtin_three_forms_coverage(core):
    t = _ok(core, "form-template-list", {})
    assert sorted(x["id"] for x in t["templates"]) == sorted(BUILTIN_TEMPLATES)
    assert sorted(x["form_id"] for x in t["templates"]) == ["cards", "longform", "qa"]
    assert t["forms_without_template"] == []
    s = _ok(core, "form-sample-list", {})
    assert sorted(x["id"] for x in s["samples"]) == sorted(BUILTIN_SAMPLES)
    assert sorted(x["form_id"] for x in s["samples"]) == ["cards", "longform", "qa"]
    assert s["forms_without_sample"] == [] and s["templates_without_sample"] == []
    # CLI list output same digest; templates come from data (ids/units match fixture files)
    cli_t = _cli_ok("form-template", "list")
    assert cli_t["registry_digest"] == t["registry_digest"]
    cli_s = _cli_ok("form-sample", "list")
    assert cli_s["registry_digest"] == s["registry_digest"]
    for name in BUILTIN_TEMPLATES:
        raw = _fixture(name)
        show = _cli_ok("form-template", "show", name)
        assert show["template"]["units"] == raw["units"]
        assert show["form_check"]["passed"] is True
        assert show["template"]["template_digest"] == raw["template_digest"]
    for name in BUILTIN_SAMPLES:
        raw = _sample_fixture(name)
        show = _cli_ok("form-sample", "show", name)
        assert show["sample"]["order"]["id"] == raw["order_id"]
        assert show["sample"]["document"]["markdown"] == raw["document"]["markdown"]
        assert show["sample"]["order"]["form_origin"]["template_id"] == raw["template_id"]


# ---------------------------------------------------------------- Q4 start from template

def test_q4_start_from_template_creates_real_order(core, tmp_path):
    root = tmp_path / "root"
    before = {p.name: _sha_file(p) for p in list(TEMPLATES_DIR.glob("*.json")) + list(SAMPLES_DIR.glob("*.json"))}
    treg_before = _ok(core, "form-template-list", {})["registry_digest"]
    # no confirm -> zero writes
    e = _cli("form-template", "start", "tmpl_longform_start", "--root", str(root)).envelope()
    assert e["exit"] != 0 and e["error"]["code"] == "NF-FT-007" and e["error"]["fix"]
    assert not (root / "orders").exists()
    # start
    r = _cli_ok("form-template", "start", "tmpl_longform_start", "--root", str(root), "--confirm", "--at", AT)
    oid = r["order_id"]
    assert r["created"] is True and r["order_id"].startswith("po_ft-tmpl-longform-start-")
    assert r["template_id"] == "tmpl_longform_start" and r["template_version"] == "1.0.0"
    assert r["form_id"] == "longform" and r["form_version"] == "1.0.0"
    assert r["delivery_units"] == ["title", "lead", "body", "sources"]
    assert Path(r["path"]).is_file() and r["rel_path"] == f"orders/{oid}.json"
    order = r["order"]
    assert order["delivery_form"]["id"] == "longform" and order["delivery_form"]["form_digest"] == r["form_digest"]
    assert order["delivery_form"]["snapshot"]["id"] == "longform" and len(order["delivery_form"]["snapshot"]["units"]) == 4
    assert order["form_origin"]["kind"] == "form_template_start"
    assert order["form_origin"]["template_id"] == "tmpl_longform_start"
    assert order["form_origin"]["template_digest"] == r["template_digest"]
    assert order["title"] == r["order"]["title"] and order["recipe"]["id"] == "rcp-longform-cost-brief"
    assert order["inputs"][0]["slot"] == "SLT-01" and len(order["inputs"][0]["digest"]) == 64
    # real order show / check
    shown = _cli_ok("order", "show", oid, "--root", str(root))
    assert shown["order"]["id"] == oid and shown["view"]["state"] == "draft"
    assert shown["order"]["form_origin"]["template_digest"] == r["template_digest"]
    chk = _cli_ok("order", "check", oid, "--root", str(root))
    assert chk["valid"] is True and chk["delivery_form"]["id"] == "longform" and chk["delivery_form"]["form_digest"] == r["form_digest"]
    # template/sample bytes & registry untouched
    after = {p.name: _sha_file(p) for p in list(TEMPLATES_DIR.glob("*.json")) + list(SAMPLES_DIR.glob("*.json"))}
    assert before == after and _ok(core, "form-template-list", {})["registry_digest"] == treg_before
    # second start -> new independent id, starter title unchanged
    r2 = _cli_ok("form-template", "start", "tmpl_longform_start", "--root", str(root), "--confirm", "--at", AT2)
    assert r2["order_id"] != oid and r2["order_id"].endswith("-002")
    assert r2["order"]["form_origin"]["template_digest"] == r["template_digest"]
    # explicit existing id -> NF-FT-008, no overwrite
    before_bytes = Path(r["path"]).read_bytes()
    e = _cli("form-template", "start", "tmpl_longform_start", "--root", str(root), "--confirm", "--id", oid).envelope()
    assert e["exit"] != 0 and e["error"]["code"] == "NF-FT-008" and Path(r["path"]).read_bytes() == before_bytes
    # started order is really can-buildable with the sample's build snapshot (only id/time differ)
    sample = _ok(core, "form-sample-show", {"id": "sample_longform_cost_brief"})["sample"]
    plan_f = _write(tmp_path / "plan.json", sample["build"]["plan"])
    inv_f = _write(tmp_path / "inv.json", sample["build"]["inventory"])
    del_f = _write(tmp_path / "delivery.json", sample["build"]["delivery"])
    cb = _cli_ok("order", "can-build", oid, "--root", str(root), "--plan", str(plan_f), "--inventory", str(inv_f), "--delivery", str(del_f))
    assert cb["verdict"] == "can_build" and cb["witness"] is not None
    assert cb["delivery_form"]["passed"] is True and cb["delivery_form"]["form_digest"] == r["form_digest"]
    # title override accepted, stored on new order
    r3 = _cli_ok("form-template", "start", "tmpl_cards_start", "--root", str(root), "--confirm", "--title", "自定义标题", "--at", AT)
    assert r3["order"]["title"] == "自定义标题" and r3["order"]["form_origin"]["template_id"] == "tmpl_cards_start"


# ---------------------------------------------------------------- Q5 open samples (all three)

def test_q5_open_sample_order_show_and_schema(core, tmp_path):
    root = tmp_path / "root"
    for sid in BUILTIN_SAMPLES:
        raw = _sample_fixture(sid)
        e = _cli("form-sample", "open", sid, "--root", str(root)).envelope()
        assert e["exit"] != 0 and e["error"]["code"] == "NF-FT-013"
        opened = _cli_ok("form-sample", "open", sid, "--root", str(root), "--confirm")
        assert opened["already"] is False and opened["order_id"] == raw["order_id"]
        assert Path(opened["path"]).is_file()
        # idempotent second open -> already true (no overwrite)
        again = _cli_ok("form-sample", "open", sid, "--root", str(root), "--confirm")
        assert again["already"] is True
        shown = _cli_ok("order", "show", raw["order_id"], "--root", str(root))
        order = shown["order"]
        assert order["id"] == raw["order_id"] and order["title"] == raw["order"]["title"]
        assert order["state"] == "draft" and order["delivery_form"]["id"] == raw["form_id"]
        assert order["delivery_form"]["snapshot"]["form_digest"] == raw["form_digest"]
        assert order["form_origin"]["template_id"] == raw["template_id"]
        assert len(order["units"] if "units" in order else order["inputs"]) >= 1
        chk = _cli_ok("order", "check", raw["order_id"], "--root", str(root))
        assert chk["valid"] is True
        _jsonschema("nf-production-order", order)
        # opened store order bytes identical to embedded sample order (原样复制)
        stored = json.loads((root / "orders" / f"{raw['order_id']}.json").read_text(encoding="utf-8"))
        assert stored == raw["order"]
    # sample open on unknown id -> NF-FT-005; conflicts not silently overwritten tested in Q10
    e = _cli("form-sample", "open", "sample_ghost", "--root", str(root), "--confirm").envelope()
    assert e["error"]["code"] == "NF-FT-005"


# ---------------------------------------------------------------- Q6 can-build all three + failure clarity

def test_q6_each_sample_real_can_build_and_failure_clear(core, tmp_path):
    root = tmp_path / "root"
    for sid in BUILTIN_SAMPLES:
        raw = _sample_fixture(sid)
        v = _cli_ok("form-sample", "verify", sid, "--root", str(root))
        assert v["passed"] is True and v["issues"] == [], (sid, v["issues"])
        assert v["open"]["valid"] is True and v["form_check"]["passed"] is True
        assert v["can_build"]["verdict"] == "can_build" and v["can_build"]["passed"] is True
        assert v["can_build"]["witness_present"] is True and v["can_build"]["blocker_count"] == 0
        assert v["export"]["passed"] is True
        # explicit CLI order-can-build on opened sample order (same real op)
        _cli_ok("form-sample", "open", sid, "--root", str(root), "--confirm")
        pf = _write(tmp_path / f"plan-{sid}.json", raw["build"]["plan"])
        inf = _write(tmp_path / f"inv-{sid}.json", raw["build"]["inventory"])
        df = _write(tmp_path / f"del-{sid}.json", raw["build"]["delivery"])
        cb = _cli_ok("order", "can-build", raw["order_id"], "--root", str(root), "--plan", str(pf), "--inventory", str(inf), "--delivery", str(df))
        _jsonschema("nf-can-build", cb)
        assert cb["verdict"] == "can_build" and cb["witness"] is not None
        assert cb["delivery_form"]["passed"] is True and cb["delivery_form"]["state"] == "passed"
        # at least one real input binding: order input digest == sha256(document.markdown)
        assert any(i["digest"] == hashlib.sha256(raw["document"]["markdown"].encode("utf-8")).hexdigest() for i in raw["order"]["inputs"])
        # recipe descriptor digest == order.recipe.digest == inventory recipe digest
        assert _digest(raw["build"]["recipe_descriptor"]) == raw["order"]["recipe"]["digest"]
        assert raw["build"]["inventory"]["recipes"][0]["digest"] == raw["order"]["recipe"]["digest"]
    # failure is explicit, not fake pass: missing required unit -> cannot_build + delivery_form blocker
    raw = _sample_fixture("sample_cards_cost_cards")
    _cli_ok("form-sample", "open", "sample_cards_cost_cards", "--root", str(root), "--confirm")
    bad_del = _write(tmp_path / "bad-del.json", {"units": ["title", "sources"], "formats": ["md"]})
    pf = _write(tmp_path / "p.json", raw["build"]["plan"]); inf = _write(tmp_path / "i.json", raw["build"]["inventory"])
    cb = _cli_ok("order", "can-build", raw["order_id"], "--root", str(root), "--plan", str(pf), "--inventory", str(inf), "--delivery", str(bad_del))
    assert cb["verdict"] == "cannot_build" and cb["witness"] is None
    assert cb["delivery_form"]["passed"] is False and cb["delivery_form"]["state"] == "violations"
    blockers = [b for b in cb["blockers"] if b["kind"] == "delivery_form"]
    assert blockers and blockers[0]["reason_code"] == "missing_required_unit" and blockers[0]["fix_options"]
    # missing inventory recipe -> cannot_build with recipe blocker (not silent pass)
    bad_inv = copy.deepcopy(raw["build"]["inventory"]); bad_inv["recipes"] = []
    bif = _write(tmp_path / "bad-inv.json", bad_inv)
    df = _write(tmp_path / "ok-del.json", raw["build"]["delivery"])
    cb2 = _cli_ok("order", "can-build", raw["order_id"], "--root", str(root), "--plan", str(pf), "--inventory", str(bif), "--delivery", str(df))
    assert cb2["verdict"] == "cannot_build" and any(b["path"] == "$.order.recipe" or b["kind"] in ("recipe", "missing_recipe") for b in cb2["blockers"])


# ---------------------------------------------------------------- Q7 real export all three forms

def test_q7_export_all_three_samples_real_files_manifest_sha(core, tmp_path):
    root = tmp_path / "root"
    exported_formats = set()
    for sid in BUILTIN_SAMPLES:
        raw = _sample_fixture(sid)
        e = _cli("form-sample", "export", sid, "--format", raw["expected"]["export_formats"][0], "--root", str(root)).envelope()
        assert e["exit"] != 0 and e["error"]["code"] == "NF-FT-010"
        for fmt in raw["expected"]["export_formats"]:
            r = _cli_ok("form-sample", "export", sid, "--format", fmt, "--root", str(root), "--confirm", "--at", AT, "--by", "tester")
            exported_formats.add((raw["form_id"], fmt))
            assert r["ok"] is True and r["format"] == fmt and r["sample_id"] == sid
            assert r["expected_matches"] is True and len(r["files"]) == 1
            frow = r["files"][0]
            out = Path(frow["path"])
            assert out.is_file() and out.stat().st_size == frow["bytes"] > 0
            assert _sha_file(out) == frow["sha256"]
            # expected outputs match actual file
            exp = next(o for o in raw["expected"]["outputs"] if o["format"] == fmt)
            assert exp["sha256"] == frow["sha256"] and exp["bytes"] == frow["bytes"] and exp["name"] == frow["name"]
            # manifest actual exists, canonical sha matches, files mirror actual bytes
            mp = Path(r["manifest_path"]); assert mp.is_file()
            manifest = r["manifest"]
            assert manifest["schema"] == "nf-export-manifest/1" and manifest["format"] == fmt
            assert manifest["files"][0]["sha256"] == frow["sha256"] and manifest["files"][0]["bytes"] == frow["bytes"]
            assert _digest(manifest) == r["manifest_sha256"]
            assert json.loads(mp.read_text(encoding="utf-8")) == manifest
            # content chain sample -> markdown -> output; template/sample digests pinned in manifest.source
            assert manifest["source"]["spec_digest"] == r["sample_digest"] == raw["sample_digest"]
            assert manifest["source"]["plan_digest"] == r["template_digest"] == raw["template_digest"]
            assert manifest["source"]["markdown_digest"] == hashlib.sha256(raw["document"]["markdown"].encode("utf-8")).hexdigest()
            assert r["chain"]["output_sha256"] == frow["sha256"]
            assert len(r["export_digest"]) == 64
            # docx real zip magic + html real tags (not just renamed markdown) for longform
            if fmt == "docx":
                assert out.read_bytes()[:2] == b"PK"
            if fmt == "html":
                text = out.read_text(encoding="utf-8")
                assert "<html" in text.lower() and len(text) > 100
            if fmt == "md":
                assert out.read_text(encoding="utf-8") == raw["document"]["markdown"]
    # each form exported at least one real format; longform covers docx too
    assert {f for f, _ in exported_formats} == {"longform", "cards", "qa"}
    assert len(exported_formats) == 8
    # explicit --out supported
    outdir = tmp_path / "custom-out"
    r = _cli_ok("form-sample", "export", "sample_cards_cost_cards", "--format", "md", "--out", str(outdir), "--confirm")
    assert Path(r["out_dir"]) == outdir and (outdir / "result.md").is_file() and (outdir / "manifest.json").is_file()
    # invalid format -> NF-FT-011 path/fix and zero writes to that format dir
    e = _cli("form-sample", "export", "sample_cards_cost_cards", "--format", "pdf", "--root", str(root), "--confirm").envelope()
    assert e["error"]["code"] == "NF-FT-011" and e["error"]["path"] == "$.format" and "md" in e["error"]["fix"]
    assert not (root / "form-sample-exports" / "sample_cards_cost_cards" / "pdf").exists()


# ---------------------------------------------------------------- Q8 template refs & form-check

def test_q8_template_form_check_alignment(core, tmp_path):
    show = _cli_ok("form-template", "show", "tmpl_qa_start")
    assert show["form_check"]["passed"] is True
    assert show["form"]["id"] == "qa" and show["form"]["form_digest"] == show["template"]["form_digest"]
    assert [u["unit_id"] for u in show["template"]["units"]] == ["title", "questions", "answers", "sources"]
    # form-check mismatch via template units: drop required source -> validate form_check / missing required
    good = _fixture("tmpl_qa_start")
    c = copy.deepcopy(good); c["units"] = [u for u in c["units"] if u["unit_id"] != "sources"]; c.pop("template_digest")
    v = _ok(core, "form-template-validate", {"template": c})
    assert v["valid"] is False and any(i["code"] == "missing_required_unit" for i in v["issues"])
    # target format declared by form but not allowed by starter -> invalid
    c = copy.deepcopy(good); c["starter"]["target_formats"] = ["epub"]; c.pop("template_digest")
    v = _ok(core, "form-template-validate", {"template": c})
    assert any(i["code"] == "format_not_allowed" and i["path"] == "$.starter.target_formats[0]" for i in v["issues"])
    # tampered form_digest (registry vs template)
    c = copy.deepcopy(good); c["form_digest"] = "1" * 64; c.pop("template_digest")
    v = _ok(core, "form-template-validate", {"template": c}); assert any(i["code"] == "form_digest_mismatch" for i in v["issues"])
    # CLI show unknown / conflict handled with fix
    e = _cli("form-template", "show", "tmpl_ghost").envelope(); assert e["error"]["code"] == "NF-FT-003" and e["error"]["fix"]


# ---------------------------------------------------------------- Q9 domain pack new form + template + sample

def test_q9_domain_pack_new_form_with_template_sample_and_missing_explicit(core, tmp_path):
    root = tmp_path / "root"
    pack = _install_pack(core, root, "brief_pack", "brief_memo", with_template=True, with_sample=True)
    # second new form in same pack without template/sample -> explicit missing, not crash
    empty_form = _form_doc("voice_note", title="语音纪要")
    _write(root / "domain_packs" / "installed" / "brief_pack" / "forms" / "voice_note.json", empty_form)
    tlist = _cli_ok("form-template", "list", "--root", str(root))
    assert len(tlist["templates"]) == 4
    nt = next(t for t in tlist["templates"] if t["id"] == pack["tmpl_id"])
    assert nt["form_id"] == "brief_memo" and nt["source"]["kind"] == "domain-pack" and nt["source"]["pack_id"] == "brief_pack"
    assert nt["source"]["path"] == f"templates/{pack['tmpl_id']}.json" and nt["source"]["pack_version"] == "2.0.0"
    assert nt["source"]["pack_digest"] == "c" * 64 and len(nt["source"]["file_digest"]) == 64
    missing_t = {m["form_id"] for m in tlist["forms_without_template"]}
    assert {"voice_note"} <= missing_t and "brief_memo" not in missing_t
    slist = _cli_ok("form-sample", "list", "--root", str(root))
    assert len(slist["samples"]) == 4
    ns = next(s for s in slist["samples"] if s["id"] == pack["sample_id"])
    assert ns["form_id"] == "brief_memo" and ns["source"]["pack_id"] == "brief_pack" and ns["template_id"] == pack["tmpl_id"]
    assert {m["form_id"] for m in slist["forms_without_sample"]} >= {"voice_note"}
    assert "brief_memo" not in {m["form_id"] for m in slist["forms_without_sample"]}
    assert slist["templates_without_sample"] == []
    # show/start/open/verify/export with new shape
    _cli_ok("form-template", "show", pack["tmpl_id"], "--root", str(root))
    started = _cli_ok("form-template", "start", pack["tmpl_id"], "--root", str(root), "--confirm", "--at", AT)
    assert started["form_id"] == "brief_memo" and started["order"]["delivery_form"]["id"] == "brief_memo"
    assert started["order"]["delivery_form"]["form_digest"] == pack["form_digest"]
    assert started["order"]["form_origin"]["template_id"] == pack["tmpl_id"]
    shown = _cli_ok("order", "show", started["order_id"], "--root", str(root))
    assert shown["order"]["delivery_form"]["id"] == "brief_memo"
    # started new-shape order is can-buildable with sample build snapshot
    pf = _write(tmp_path / "p.json", pack["sample"]["build"]["plan"]); inf = _write(tmp_path / "i.json", pack["sample"]["build"]["inventory"]); df = _write(tmp_path / "d.json", pack["sample"]["build"]["delivery"])
    cb = _cli_ok("order", "can-build", started["order_id"], "--root", str(root), "--plan", str(pf), "--inventory", str(inf), "--delivery", str(df))
    assert cb["verdict"] == "can_build" and cb["delivery_form"]["passed"] is True
    v = _cli_ok("form-sample", "verify", pack["sample_id"], "--root", str(root))
    assert v["passed"] is True and v["can_build"]["verdict"] == "can_build" and v["export"]["passed"] is True
    raw = pack["sample"]
    _cli_ok("form-sample", "open", pack["sample_id"], "--root", str(root), "--confirm")
    shown2 = _cli_ok("order", "show", raw["order_id"], "--root", str(root))
    assert shown2["order"]["delivery_form"]["id"] == "brief_memo"
    ex = _cli_ok("form-sample", "export", pack["sample_id"], "--format", "md", "--root", str(root), "--confirm", "--at", AT)
    assert ex["expected_matches"] is True and ex["files"][0]["sha256"] == raw["expected"]["outputs"][0]["sha256"]
    assert Path(ex["files"][0]["path"]).is_file()
    # start unknown template -> NF-FT-003 with fix (no crash)
    e = _cli("form-template", "start", "tmpl_no_such", "--root", str(root), "--confirm").envelope()
    assert e["error"]["code"] == "NF-FT-003" and e["error"]["fix"]


# ---------------------------------------------------------------- Q10 copy / isolation / no half-file

def test_q10_copy_isolation_and_failures_leave_no_half_file(core, tmp_path):
    root = tmp_path / "root"
    raw_t = _fixture("tmpl_cards_start"); raw_s = _sample_fixture("sample_cards_cost_cards")
    tf_bytes = (TEMPLATES_DIR / "tmpl_cards_start.json").read_bytes()
    sf_bytes = (SAMPLES_DIR / "sample_cards_cost_cards.json").read_bytes()
    r = _cli_ok("form-template", "start", "tmpl_cards_start", "--root", str(root), "--confirm", "--at", AT)
    oid = r["order_id"]; order_path = Path(r["path"]); orig_bytes = order_path.read_bytes()
    r2 = _cli_ok("form-template", "start", "tmpl_cards_start", "--root", str(root), "--confirm", "--at", AT2)
    assert r2["order_id"] != oid and r2["order"]["title"] == r["order"]["title"]
    # edit new order independently -> only that order changes
    patch = _write(tmp_path / "patch.json", {"title": "独立编辑后的标题"})
    _cli_ok("order", "edit", oid, "--root", str(root), "--from", str(patch), "--at", AT)
    show1 = _cli_ok("order", "show", oid, "--root", str(root))
    show2 = _cli_ok("order", "show", r2["order_id"], "--root", str(root))
    assert show1["order"]["title"] == "独立编辑后的标题" and show2["order"]["title"] == r2["order"]["title"]
    assert show1["order"]["form_origin"]["template_digest"] == r["template_digest"] == show2["order"]["form_origin"]["template_digest"]
    assert (TEMPLATES_DIR / "tmpl_cards_start.json").read_bytes() == tf_bytes
    assert (SAMPLES_DIR / "sample_cards_cost_cards.json").read_bytes() == sf_bytes
    # failed start on existing id: no overwrite, no tmp/lock leftovers
    before_list = sorted(p.name for p in (root / "orders").iterdir())
    edited_bytes = order_path.read_bytes()
    e = _cli("form-template", "start", "tmpl_cards_start", "--root", str(root), "--confirm", "--id", oid).envelope()
    assert e["error"]["code"] == "NF-FT-008"
    assert order_path.read_bytes() == edited_bytes
    after_list = sorted(p.name for p in (root / "orders").iterdir())
    assert before_list == after_list and not any(n.endswith(".lock") or n.startswith(".tmp-") for n in after_list)
    # failed export invalid format -> no out_dir / no files
    e = _cli("form-sample", "export", "sample_cards_cost_cards", "--format", "pdf", "--root", str(root), "--confirm").envelope()
    assert e["error"]["code"] == "NF-FT-011"
    assert not (root / "form-sample-exports" / "sample_cards_cost_cards" / "pdf").exists()
    # export to an out path that is a file -> NF-FT-016, no partial manifest
    blocker = tmp_path / "blocker-file"; blocker.write_text("x", encoding="utf-8")
    e = _cli("form-sample", "export", "sample_cards_cost_cards", "--format", "md", "--out", str(blocker), "--confirm").envelope()
    assert e["error"]["code"] == "NF-FT-016" and e["error"]["fix"]
    # open sample conflict: existing order same id with different content -> NF-FT-014, bytes preserved
    root2 = tmp_path / "root2"
    patch2 = _write(tmp_path / "patch2.json", {"tags": ["other"]})
    _cli_ok("order", "new", "--root", str(root2), "--id", raw_s["order_id"], "--title", "别的内容", "--form", "cards", "--from", str(patch2), "--at", AT)
    existing = (root2 / "orders" / f"{raw_s['order_id']}.json").read_bytes()
    e = _cli("form-sample", "open", "sample_cards_cost_cards", "--root", str(root2), "--confirm").envelope()
    assert e["error"]["code"] == "NF-FT-014" and (root2 / "orders" / f"{raw_s['order_id']}.json").read_bytes() == existing
    assert not any(n.name.endswith(".lock") or n.name.startswith(".tmp-") for n in (root2 / "orders").iterdir())
    # failed/no-confirm writes -> zero side effects
    root3 = tmp_path / "root3"
    assert _cli("form-template", "start", "tmpl_cards_start", "--root", str(root3)).envelope()["error"]["code"] == "NF-FT-007"
    assert _cli("form-sample", "open", "sample_cards_cost_cards", "--root", str(root3)).envelope()["error"]["code"] == "NF-FT-013"
    assert _cli("form-sample", "export", "sample_cards_cost_cards", "--format", "md", "--root", str(root3)).envelope()["error"]["code"] == "NF-FT-010"
    assert not root3.exists() or not any(root3.rglob("*"))


# ---------------------------------------------------------------- Q11 version / provenance / stale

def test_q11_version_provenance_template_upgrade_does_not_change_existing_order(core, tmp_path):
    root = tmp_path / "root"
    p = _install_pack(core, root, "evo_pack", "evo_brief", with_template=True, with_sample=True, template_version="1.0.0")
    o1 = _cli_ok("form-template", "start", p["tmpl_id"], "--root", str(root), "--confirm", "--at", AT)
    assert o1["template_version"] == "1.0.0" and o1["template_digest"] == p["template_digest"]
    o1_bytes = (Path(o1["path"])).read_bytes()
    old_digest = p["template_digest"]
    # upgrade template in-place: new version/digest, same id; sample still references old template digest -> stale
    t2 = copy.deepcopy(p["template"]); t2["version"] = "2.0.0"; t2["title"] += " v2"; t2["units"][0]["prompt"] += "（v2 新提示）"
    t2.pop("template_digest"); t2["template_digest"] = _digest(t2)
    assert t2["template_digest"] != old_digest
    _write(root / "domain_packs" / "installed" / "evo_pack" / "templates" / f"{p['tmpl_id']}.json", t2)
    # old order still valid & unchanged; form_origin keeps old version/digest (not silently upgraded)
    shown = _cli_ok("order", "show", o1["order_id"], "--root", str(root))
    assert shown["order"]["form_origin"]["template_digest"] == old_digest and shown["order"]["form_origin"]["template_version"] == "1.0.0"
    assert Path(o1["path"]).read_bytes() == o1_bytes
    assert _cli_ok("order", "check", o1["order_id"], "--root", str(root))["valid"] is True
    # new start uses v2; old order untouched
    o2 = _cli_ok("form-template", "start", p["tmpl_id"], "--root", str(root), "--confirm", "--at", AT2)
    assert o2["template_version"] == "2.0.0" and o2["template_digest"] == t2["template_digest"]
    assert o2["order"]["form_origin"]["template_digest"] == t2["template_digest"]
    assert Path(o1["path"]).read_bytes() == o1_bytes
    # old sample is stale: registry lists it invalid (template_digest_mismatch), verify refused with fix (not silently current)
    slist = _cli_ok("form-sample", "list", "--root", str(root))
    assert p["sample_id"] not in [s["id"] for s in slist["samples"]]
    inv_entry = next(i for i in slist["invalid"] if i["id"] == p["sample_id"])
    assert any(it["code"] == "template_digest_mismatch" for it in inv_entry["issues"])
    e = _cli("form-sample", "verify", p["sample_id"], "--root", str(root)).envelope()
    assert e["error"]["code"] == "NF-FT-006" and "template_digest_mismatch" in e["error"]["message"] and e["error"]["fix"]
    # stale sample validate (draft with old digest) reports template_digest_mismatch with path/fix
    v = _ok(core, "form-sample-validate", {"root": str(root), "sample": p["sample"]})
    assert v["valid"] is False and any(i["code"] == "template_digest_mismatch" for i in v["issues"])


# ---------------------------------------------------------------- Q12 errors / boundaries

def test_q12_errors_boundaries_no_partial_success(core, tmp_path):
    root = tmp_path / "root"; root.mkdir()
    # unknown template/sample
    assert _cli("form-template", "start", "tmpl_nope", "--root", str(root), "--confirm").envelope()["error"]["code"] == "NF-FT-003"
    assert _cli("form-template", "show", "tmpl_nope").envelope()["error"]["code"] == "NF-FT-003"
    assert _cli("form-sample", "show", "sample_nope").envelope()["error"]["code"] == "NF-FT-005"
    assert _cli("form-sample", "verify", "sample_nope").envelope()["error"]["code"] == "NF-FT-005"
    # bad path / id stress: no file outside root
    e = _cli("form-template", "start", "tmpl_cards_start", "--root", str(root), "--confirm", "--id", "../evil").envelope()
    assert e["error"]["code"] == "NF-FT-001" and e["error"]["path"] == "$.id"
    e = _cli("form-template", "start", "tmpl_cards_start", "--root", str(root), "--confirm", "--id", "po_" + "a" * 90).envelope()
    assert e["error"]["code"] == "NF-FT-001"
    assert not (tmp_path / "evil.json").exists()
    e = _cli("form-sample", "export", "../etc", "--format", "md", "--root", str(root), "--confirm").envelope()
    assert e["error"]["code"] == "NF-FT-005"
    # corrupt template JSON in domain pack -> invalid listed, exit 0; builtin unaffected; start bad id -> NF-FT-004 with fix
    bad_dir = root / "domain_packs" / "installed" / "bad_pack" / "templates"; bad_dir.mkdir(parents=True)
    (bad_dir / "corrupt.json").write_text("{not json", encoding="utf-8")
    # template referencing unknown form
    ghost = copy.deepcopy(_fixture("tmpl_cards_start")); ghost["id"] = "tmpl_ghost_form"; ghost["form_id"] = "no_such_form"; ghost.pop("template_digest")
    _write(bad_dir / "ghost.json", ghost)
    tl = _cli_ok("form-template", "list", "--root", str(root))
    assert any(i["code"] == "bad_json" for i in tl["invalid"]) and any(i["code"] == "unknown_form" for i in tl["invalid"])
    assert len(tl["templates"]) == 3 and not (root / "orders").exists()
    e = _cli("form-template", "start", "tmpl_ghost_form", "--root", str(root), "--confirm").envelope()
    assert e["error"]["code"] == "NF-FT-004" and e["error"]["fix"]
    # sample claiming wrong output hash with valid sample_digest -> structural list ok, verify fails (no fake pass)
    bads = copy.deepcopy(_sample_fixture("sample_cards_cost_cards"))
    bads["id"] = "sample_cards_badout"; bads["expected"]["outputs"][0]["sha256"] = "0" * 64; bads.pop("sample_digest"); bads["sample_digest"] = _digest(bads)
    _write(root / "domain_packs" / "installed" / "bad_pack" / "samples" / "badout.json", bads)
    sl = _cli_ok("form-sample", "list", "--root", str(root))
    assert any(s["id"] == "sample_cards_badout" for s in sl["samples"])
    v = _cli_ok("form-sample", "verify", "sample_cards_badout", "--root", str(root))
    assert v["passed"] is False and any(i["code"] == "export_output_mismatch" for i in v["issues"])
    _all_issues_valid(v["issues"])
    # tampered sample with form mismatch via validate -> invalid with issues path/fix
    c = copy.deepcopy(_sample_fixture("sample_cards_cost_cards")); c["id"] = "x"; c["form_version"] = "9.9.9"; c.pop("sample_digest")
    p = _write(tmp_path / "bad_sample.json", c)
    env = _cli("form-sample", "validate", str(p)).envelope(); assert env["exit"] == 0 and env["result"]["valid"] is False
    _all_issues_valid(env["result"]["issues"])
    # template draft bad starter (recipe incomplete / no starter) -> validate invalid with path/fix
    c = copy.deepcopy(_fixture("tmpl_cards_start")); c["starter"].pop("recipe_version"); c.pop("template_digest")
    v = _ok(core, "form-template-validate", {"template": c})
    assert v["valid"] is False and any(i["code"] == "incomplete_recipe" for i in v["issues"])
    # sample referencing unknown template -> issue unknown_template
    c = copy.deepcopy(_sample_fixture("sample_cards_cost_cards")); c["template_id"] = "tmpl_nope"; c.pop("sample_digest")
    v = _ok(core, "form-sample-validate", {"sample": c}); assert any(i["code"] == "unknown_template" for i in v["issues"])
    # empty units template / empty markdown sample -> schema invalid
    c = copy.deepcopy(_fixture("tmpl_cards_start")); c["units"] = []; c.pop("template_digest")
    v = _ok(core, "form-template-validate", {"template": c}); assert any(i["code"] == "schema_invalid" for i in v["issues"])
    c = copy.deepcopy(_sample_fixture("sample_cards_cost_cards")); c["document"]["markdown"] = ""; c.pop("sample_digest")
    v = _ok(core, "form-sample-validate", {"sample": c}); assert any(i["code"] == "schema_invalid" for i in v["issues"])


# ---------------------------------------------------------------- Q13 permissions / three surfaces / safety

def test_q13_capability_permissions_three_surfaces_and_no_eval(core):
    tools = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    by_op = {o["name"]: o for o in tools["ops"]}
    for op in READ_OPS:
        assert by_op[op]["side_effect"] == "none" and by_op[op]["documented"] is True and by_op[op]["request_fields"], op
    for op in WRITE_OPS:
        assert by_op[op]["side_effect"] == "fs_write" and by_op[op]["documented"] is True and by_op[op]["request_fields"], op
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    ents = {e["name"]: e for e in reg["entries"]}
    for op in READ_OPS:
        e = ents[op]
        assert e["annotations"]["readOnlyHint"] is True and e["consent_required"] is False and e["capability"] is None, op
        assert e["input_schema"].get("additionalProperties") is False
    for op in WRITE_OPS:
        e = ents[op]
        assert e["annotations"]["readOnlyHint"] is False and e["consent_required"] is True and e["capability"] == "edit", op
        assert e["input_schema"].get("additionalProperties") is False
        assert e["input_schema"]["required"] and e["examples"] and any("output" in x for x in e["examples"]), op
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    assert mcp["registry_digest"] == reg["registry_digest"]
    by_mcp = {t["name"]: t for t in mcp["tools"]}
    for op in READ_OPS + WRITE_OPS:
        assert by_mcp[op]["inputSchema"] == ents[op]["input_schema"]
        assert by_mcp[op]["annotations"] == ents[op]["annotations"]
    tui_src = (REPO / "tui" / "_capability_catalog.py").read_text(encoding="utf-8")
    help_src = (REPO / "app" / "cli" / "nf_app" / "capability_help_generated.py").read_text(encoding="utf-8")
    for op in READ_OPS + WRITE_OPS:
        assert op in tui_src and op in help_src
    # CLI vs core same list/show/verify digests (read ops need no consent)
    assert _cli_ok("form-template", "list")["registry_digest"] == _ok(core, "form-template-list", {})["registry_digest"]
    assert _cli_ok("form-sample", "list")["registry_digest"] == _ok(core, "form-sample-list", {})["registry_digest"]
    assert _cli_ok("form-template", "show", "tmpl_cards_start")["template"]["template_digest"] == _ok(core, "form-template-show", {"id": "tmpl_cards_start"})["template"]["template_digest"]
    cli_v = _cli_ok("form-sample", "verify", "sample_cards_cost_cards")
    core_v = _ok(core, "form-sample-verify", {"id": "sample_cards_cost_cards"})
    assert cli_v["verify_digest"] == core_v["verify_digest"] and cli_v["passed"] is True
    # no eval/script: unknown fields rejected by closed schemas
    t = copy.deepcopy(_fixture("tmpl_cards_start")); t["script"] = "print(1)"; t.pop("template_digest")
    v = _ok(core, "form-template-validate", {"template": t})
    assert v["valid"] is False and any(i["code"] == "schema_invalid" for i in v["issues"])
    s = copy.deepcopy(_sample_fixture("sample_cards_cost_cards")); s["eval"] = "os.system('x')"; s.pop("sample_digest")
    v = _ok(core, "form-sample-validate", {"sample": s})
    assert v["valid"] is False and any(i["code"] == "schema_invalid" for i in v["issues"])
    # write ops never write on missing confirm (verified deeper in Q4/Q10), and all error envelopes carry path/fix
    for args in (("form-template", "start", "tmpl_cards_start", "--root", "Z:/no/such/root"),
                 ("form-sample", "export", "sample_cards_cost_cards", "--format", "md", "--root", "Z:/no/such/root")):
        env = _cli(*args).envelope(); assert env["exit"] != 0 and env["error"]["fix"]


# ---------------------------------------------------------------- Q14 Studio static surface (honest partial)

def test_q14_studio_static_surface():
    src = REPO / "app" / "windows" / "src"
    files = [src / "NFStudio.App" / "Pages" / "FormTemplatePage.xaml",
             src / "NFStudio.App" / "Pages" / "FormTemplatePage.xaml.cs",
             src / "NFStudio.App.Core" / "FormTemplateService.cs",
             src / "NFStudio.App" / "AppServices.cs",
             src / "NFStudio.App" / "MainWindow.xaml",
             src / "NFStudio.App" / "MainWindow.xaml.cs"]
    for p in files:
        assert p.is_file(), f"Studio 静态面缺 {p}"
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in files)
    code = (src / "NFStudio.App" / "Pages" / "FormTemplatePage.xaml.cs").read_text(encoding="utf-8")
    zh = {d.attrib["name"]: (d.findtext("value") or "") for d in ET.parse(
        src / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw").getroot().findall("data")}
    ux_ref = re.compile(r'UxText\.(?:Get|Format)\("([^"]+)"')
    text = text + "\n" + "\n".join(zh.get(k, "") for k in ux_ref.findall(code))
    for needle in ("form-template-list", "form-template-show", "form-template-start", "form-sample-list",
                   "form-sample-show", "form-sample-verify", "form-sample-open", "form-sample-export",
                   "FormTemplateService", "FormTemplatePage", "OnFormTemplates",
                   "以此形态开一单", "AccessKey", "AutomationProperties", "LiveSetting", "NF-FT-", "order"):
        assert needle in text, f"Studio 静态面缺 {needle}"
    xaml = (src / "NFStudio.App" / "Pages" / "FormTemplatePage.xaml").read_text(encoding="utf-8")
    assert "AutomationProperties.Name" in xaml and "AccessKey" in xaml and "ListView" in xaml
    for b in ("StartButton", "OpenSampleButton", "VerifyButton", "ExportButton", "ConfirmCheck"):
        assert b in xaml


# ---------------------------------------------------------------- performance budgets

def test_performance_list100_and_start(core, tmp_path):
    root = tmp_path / "root"
    tdir = root / "domain_packs" / "installed" / "perf_pack" / "templates"
    base = _fixture("tmpl_longform_start")
    tdir.mkdir(parents=True)
    for i in range(100):
        t = copy.deepcopy(base); t["id"] = f"tmpl_perf_{i:03d}"; t.pop("template_digest"); t["template_digest"] = _digest(t)
        _write(tdir / f"tmpl_perf_{i:03d}.json", t)
    tl = _ok(core, "form-template-list", {"root": str(root)})
    assert tl["counts"]["templates"] == 103 and tl["counts"]["invalid"] == 0

    def _list_round():
        inner = []
        for _ in range(20):
            t0 = time.perf_counter(); _ok(core, "form-template-list", {"root": str(root)}); inner.append((time.perf_counter() - t0) * 1000)
        return inner

    listing = perf_gate.measure(_list_round, [
        {"id": "v6_34.template_list.p95", "budget_ms": 100.0, "metric": "p95"},
    ])[0]
    state = {"n": 0}

    def _start_round():
        inner = []
        for _ in range(8):
            state["n"] += 1
            r = tmp_path / f"r{state['n']}"
            t0 = time.perf_counter()
            out = _ok(core, "form-template-start", {"root": str(r), "template_id": "tmpl_cards_start", "confirm": True, "at": AT})
            inner.append((time.perf_counter() - t0) * 1000)
            assert out["created"] is True
        return inner

    starts = perf_gate.measure(_start_round, [
        {"id": "v6_34.template_start.p95", "budget_ms": 300.0, "metric": "p95"},
    ])[0]
    print(f"[perf v6-34] list103 {listing.metric}={listing.measured_ms:.1f}ms start {starts.metric}={starts.measured_ms:.1f}ms")
    perf_gate.enforce([listing, starts])
