"""V6-36 按形态起步（nf-start-state/1）S1–S5 验收：Q1–Q14 + 域包自定义形态 + 错误零写 + 性能。

运行：python -m pytest app/tests/test_v6_36_e2e.py -q
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import time
from pathlib import Path

import jsonschema
import pytest

import perf_gate

from conftest import REPO, run_cli_inprocess as run_cli

AT = "2026-12-17T19:40:00+08:00"
SCHEMA_DIR = REPO / "app" / "schema"
VALID_DIR = REPO / "app" / "fixtures" / "schema" / "valid"
INVALID_DIR = REPO / "app" / "fixtures" / "schema" / "invalid"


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
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=180, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0, env
    return env["result"]


def _fail(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0, env
    e = env["error"]
    assert e.get("code") and e.get("message") and e.get("fix") and e.get("path"), e
    return e


def _cli(*args: str, stdin: bytes | None = None):
    return run_cli("--json", *args, stdin=stdin)


def _cli_ok(*args: str, stdin: bytes | None = None) -> dict:
    env = _cli(*args, stdin=stdin).envelope()
    assert env["exit"] == 0, env
    return env["result"]


def _cli_err(*args: str) -> dict:
    env = _cli(*args).envelope()
    assert env["exit"] != 0, env
    e = env["error"]
    assert e.get("code") and e.get("message") and e.get("fix")
    return e


def _write(path: Path, obj) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def _snap(root: Path) -> dict:
    """目录内所有文件（相对路径 → sha256）作为零写断言快照。"""
    if not root.exists():
        return {"<missing>": "1"}
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[p.relative_to(root).as_posix()] = _sha_file(p)
    return out


def _new(core: Path, root: Path, at: str = AT, **extra) -> dict:
    req = {"root": str(root), "confirm": True, "at": at}
    req.update(extra)
    return _ok(core, "start-new", req)


def _choose(core: Path, root: Path, sid: str, form: str, at: str = AT, **extra) -> dict:
    req = {"root": str(root), "id": sid, "form_id": form, "confirm": True, "at": at}
    req.update(extra)
    return _ok(core, "start-choose", req)


def _start(core: Path, root: Path, sid: str, kind: str, at: str = AT, **extra) -> dict:
    req = {"root": str(root), "id": sid, "kind": kind, "confirm": True, "at": at}
    req.update(extra)
    return _ok(core, "start-start", req)


def _sample_flow(core: Path, root: Path, form: str, sample: str, at: str = AT) -> dict:
    sid = _new(core, root, at=at)["state"]["id"]
    _choose(core, root, sid, form, at=at)
    return _start(core, root, sid, "sample", at=at, sample_id=sample)


# ------------------------------------------------- V6-34 domain pack helper（同其 e2e：纯数据，不改核心）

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


def _catalog_put(root: Path, pack: str, version: str, digest: str, title: str = "") -> None:
    cp = root / "domain_packs" / "catalog.json"
    doc = {"entries": []}
    if cp.is_file():
        doc = json.loads(cp.read_text(encoding="utf-8"))
    entries = [e for e in doc.get("entries", []) if e.get("pack_id") != pack]
    entries.append({"pack_id": pack, "version": version, "title": title, "digest": digest, "installed_at": AT})
    doc["entries"] = entries
    _write(cp, doc)


def _install_pack(core: Path, root: Path, pack: str, form_id: str, *, with_template: bool = True,
                  with_sample: bool = True, template_version: str = "1.0.0", title_suffix: str = "",
                  pack_version: str = "2.0.0", pack_digest: str = "c" * 64) -> dict:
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
    out.update({"template": tmpl, "template_digest": tmpl["template_digest"], "tmpl_id": tmpl_id})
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
    base = json.loads((REPO / "app" / "fixtures" / "form-samples" / "sample_cards_cost_cards.json").read_text(encoding="utf-8"))
    plan = copy.deepcopy(base["build"]["plan"])
    inv = copy.deepcopy(base["build"]["inventory"])
    inv["recipes"] = [{"id": recipe_id, "version": "1.0.0", "digest": recipe_digest}]
    inv["source"] = f"v6-36-domain-pack:{pack}"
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


# ---------------------------------------------------------------- Q1

def test_q01_start_state_schema_and_digest(core, tmp_path):
    # fixtures 正/反样例由 schema tests 全量覆盖；这里实跑并校验运行时 state 与 digest 复算
    valid = json.loads((VALID_DIR / "nf-start-state" / "minimal.json").read_text(encoding="utf-8"))
    _jsonschema("nf-start-state", valid)
    root = tmp_path / "root"
    ns = _new(core, root)
    st = ns["state"]
    _jsonschema("nf-start-state", st)
    body = copy.deepcopy(st); d = body.pop("state_digest")
    assert _digest(body) == d == ns["state_digest"]
    assert st["options_digest"] == _digest(st["options"])
    for key in ("schema", "id", "step", "step_count", "options", "chosen_form", "start_kind", "status", "order_id", "state_digest"):
        assert key in st, key
    raw = (root / "start-states" / f"{st['id']}.json").read_bytes()
    assert raw == _canon(st), "state 落盘必须是 canonical JSON"
    # state schema 拒绝坏 step/缺 options/多 persona 字段（schema 反样例）
    for name in ("inv-missing-options.json", "inv-step-4.json", "inv-persona-field.json"):
        doc = json.loads((INVALID_DIR / "nf-start-state" / name).read_text(encoding="utf-8"))
        errs = list(jsonschema.Draft202012Validator(json.loads((SCHEMA_DIR / "nf-start-state.schema.json").read_text(encoding="utf-8"))).iter_errors(doc))
        assert errs, name
    # digest 被改/损坏 → start-show NF-ST-003 零写；不静默信任
    sid = st["id"]
    p = root / "start-states" / f"{sid}.json"
    cur = json.loads(p.read_text(encoding="utf-8")); cur["step"] = 2
    p.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    before = _snap(root)
    e = _fail(core, "start-show", {"root": str(root), "id": sid})
    assert e["code"] == "NF-ST-003" and e["path"] == "$.state_digest", e
    assert _snap(root) == before
    # 坏 JSON → NF-ST-003（不崩）
    p.write_text("{not json", encoding="utf-8")
    e = _fail(core, "start-show", {"root": str(root), "id": sid})
    assert e["code"] == "NF-ST-003" and e["fix"]


# ---------------------------------------------------------------- Q2

def test_q02_options_from_registry_include_custom_forms(core, tmp_path):
    root = tmp_path / "root"
    base = _ok(core, "start-options", {"root": str(root)})
    assert [o["form_id"] for o in base["options"]] == ["cards", "longform", "qa"]
    assert base["first_question"] == "form"
    info = _install_pack(core, root, "memo_pack", "brief_memo", with_template=True, with_sample=True)
    _install_pack(core, root, "memo_pack", "voice_note", with_template=False)
    res = _ok(core, "start-options", {"root": str(root)})
    opts = {o["form_id"]: o for o in res["options"]}
    assert sorted(opts) == ["brief_memo", "cards", "longform", "qa", "voice_note"], sorted(opts)
    bm = opts["brief_memo"]
    assert bm["title"] == "简报" and bm["version"] == "1.0.0" and bm["form_digest"] == info["form_digest"]
    assert bm["has_template"] is True and bm["has_sample"] is True
    assert bm["template_count"] == 1 and bm["sample_count"] == 1
    assert bm["template_ids"] == [info["tmpl_id"]] and bm["sample_ids"] == [info["sample_id"]]
    assert bm["source"]["kind"] == "domain-pack" and bm["source"]["pack_id"] == "memo_pack"
    vn = opts["voice_note"]
    assert vn["has_template"] is False and vn["has_sample"] is False
    assert vn["template_count"] == 0 and vn["sample_count"] == 0
    assert vn["template_ids"] == [] and vn["sample_ids"] == []
    # 顺序/选项由 registry 决定（不是硬编码三形）；三内置仍在且各带模板/样例
    for fid in ("longform", "cards", "qa"):
        assert opts[fid]["has_template"] and opts[fid]["has_sample"]
    assert res["options_digest"] == _digest(res["options"])
    assert res["counts"]["forms"] == 5 and res["counts"]["templates"] == 4 and res["counts"]["samples"] == 4
    assert res["registry_digest"] and res["registry_digest"] != base["registry_digest"]
    # CLI 同一 options/options_digest
    cli = _cli_ok("start", "options", "--root", str(root))
    assert cli["options"] == res["options"] and cli["options_digest"] == res["options_digest"]
    assert cli["registry_digest"] == res["registry_digest"]


# ---------------------------------------------------------------- Q3

def test_q03_no_persona_industry_role_question(core, tmp_path):
    schema = json.loads((SCHEMA_DIR / "nf-start-state.schema.json").read_text(encoding="utf-8"))
    banned = {"persona", "industry", "role", "audience", "persona_fields", "role_fields", "industry_fields"}
    assert not (set(schema["properties"]) & banned)
    assert not (set(schema["properties"]["options"]["items"]["properties"]) & banned)
    root = tmp_path / "root"
    res = _ok(core, "start-options", {"root": str(root)})
    assert res["first_question"] == "form"
    assert not (set(res) & banned)
    expected_keys = {"form_id", "title", "version", "form_digest", "source", "template_count", "sample_count",
                     "has_template", "has_sample", "template_ids", "sample_ids"}
    for o in res["options"]:
        assert set(o) == expected_keys, set(o)
    ns = _new(core, root)
    assert not (set(ns["state"]) & banned)
    # 首屏/首问只出现形态选择（版本/计数/来源），无人群/行业/岗位问题文本
    cli_human = run_cli("start", "options", "--root", str(root)).stdout
    assert "这次要产出什么形态" in cli_human
    for bad in ("你的行业", "目标人群", "你的岗位", "target audience", "industry?"):
        assert bad not in cli_human
    # CLI 需要显式选择形态；new 不接受 --form 静默默认（必须走 choose）
    before = _snap(root)
    e = _cli_err("start", "new", "--root", str(root), "--confirm", "--form", "longform")
    # argparse 未定义 --form → NF-E-003 用法错误（零写）即证明 new 不肯默认选形态
    assert e["code"]
    assert _snap(root) == before


# ---------------------------------------------------------------- Q4

def test_q04_choose_only_registered_form_shows_choices(core, tmp_path):
    root = tmp_path / "root"
    ns = _new(core, root)
    sid = ns["state"]["id"]
    o = _ok(core, "start-options", {"root": str(root)})
    lf = next(x for x in o["options"] if x["form_id"] == "longform")
    ch = _choose(core, root, sid, "longform")
    assert ch["step"] == 2 and ch["step_count"] == 2 and ch["already"] is False
    cf = ch["chosen_form"]
    assert cf["form_id"] == "longform" and cf["version"] == lf["version"] and cf["form_digest"] == lf["form_digest"]
    assert cf["title"] == lf["title"] and cf["source"]["kind"] == "builtin"
    choices = ch["choices"]
    assert [t["id"] for t in choices["templates"]] == ["tmpl_longform_start"]
    assert [s["id"] for s in choices["samples"]] == ["sample_longform_cost_brief"]
    assert choices["blank"]["available"] is True and "title" in choices["blank"]["requires"]
    assert choices["missing"] == []
    st = _ok(core, "start-show", {"root": str(root), "id": sid})["state"]
    assert st["step"] == 2 and st["chosen_form"]["form_digest"] == lf["form_digest"]
    # 重复同形态幂等 already=true，digest 不变
    again = _choose(core, root, sid, "longform")
    assert again["already"] is True and again["state_digest"] == ch["state_digest"]
    # 未知 form：NF-ST-004 零写
    before = _snap(root)
    e = _fail(core, "start-choose", {"root": str(root), "id": sid, "form_id": "ghost_form", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-004" and e["path"] == "$.form_id" and "nf start options" in e["fix"]
    assert _snap(root) == before
    # 版本不对：NF-ST-004 零写
    e = _fail(core, "start-choose", {"root": str(root), "id": sid, "form_id": "longform", "form_version": "9.9.9", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-004" and e["path"] == "$.form_version"
    assert _snap(root) == before
    # 换成 cards：history replaced 记录原选择
    ch2 = _choose(core, root, sid, "cards")
    assert ch2["chosen_form"]["form_id"] == "cards" and ch2["step"] == 2 and ch2["step_count"] == 2
    last = ch2["state"]["history"][-1]
    assert last["action"] == "choose" and last["replaced_form"]["form_id"] == "longform" and last["replaced_form_id"] == "longform"
    assert [s["id"] for s in ch2["choices"]["samples"]] == ["sample_cards_cost_cards"]


# ---------------------------------------------------------------- Q5

def test_q05_three_start_kinds_and_explicit_missing(core, tmp_path):
    root = tmp_path / "root"
    # sample
    s = _sample_flow(core, root, "longform", "sample_longform_cost_brief")
    assert s["start_kind"] == "sample" and s["order"]["id"] == s["order_id"]
    assert s["order"]["form_origin"]["kind"] in ("form_template_start", "form_sample_open")
    assert s["order"]["delivery_form"]["id"] == "longform"
    # template
    sid = _new(core, root, at="2026-12-17T19:41:00+08:00")["state"]["id"]
    _choose(core, root, sid, "cards", at=AT)
    t = _start(core, root, sid, "template", template_id="tmpl_cards_start")
    assert t["start_kind"] == "template" and t["order"]["state"] == "draft"
    assert t["order"]["delivery_form"]["id"] == "cards"
    assert t["order"]["form_origin"]["kind"] == "form_template_start" and t["order"]["form_origin"]["template_id"] == "tmpl_cards_start"
    # blank
    sid = _new(core, root, at="2026-12-17T19:42:00+08:00")["state"]["id"]
    _choose(core, root, sid, "qa", at=AT)
    b = _start(core, root, sid, "blank", title="空白问答：成本口径")
    assert b["start_kind"] == "blank" and b["order"]["title"] == "空白问答：成本口径"
    assert b["order"]["state"] == "draft" and b["order"]["delivery_form"]["id"] == "qa"
    # 缺模板/样例的域包自定义形态：显式 missing；blank 仍可用；template/sample 起点拒绝
    _install_pack(core, root, "bare_pack", "voice_note", with_template=False)
    sid = _new(core, root, at="2026-12-17T19:43:00+08:00")["state"]["id"]
    ch = _choose(core, root, sid, "voice_note", at=AT)
    c = ch["choices"]
    assert c["templates"] == [] and c["samples"] == [] and c["blank"]["available"] is True
    assert {m["kind"] for m in c["missing"]} == {"template", "sample"}
    assert {m["code"] for m in c["missing"]} == {"NF-ST-010", "NF-ST-011"}
    for m in c["missing"]:
        assert m["available"] is False and m["message"] and m["fix"]
    before = _snap(root)
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "template", "template_id": "tmpl_voice_note_start", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-010" and e["path"] == "$.template_id" and e["fix"]
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "sample", "sample_id": "sample_voice_note_basic", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-011" and e["path"] == "$.sample_id" and e["fix"]
    assert _snap(root) == before
    b2 = _start(core, root, sid, "blank", title="无模板形态空白单")
    assert b2["order"]["delivery_form"]["id"] == "voice_note" and b2["order"]["title"] == "无模板形态空白单"


# ---------------------------------------------------------------- Q6

def test_q06_steps_le3_real_step_count(core, tmp_path):
    root = tmp_path / "root"
    ns = _new(core, root)
    sid = ns["state"]["id"]
    assert (ns["step"], ns["step_count"], ns["step_total"]) == (1, 1, 3)
    assert ns["state"]["history"][-1]["action"] == "new"
    sh = _ok(core, "start-show", {"root": str(root), "id": sid})
    assert (sh["step"], sh["step_count"], sh["step_total"], sh["status"]) == (1, 1, 3, "open")
    # 未 choose 不能直接 start（不是隐藏步骤/跳过步骤）
    before = _snap(root)
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "blank", "title": "x", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-008" and e["path"] == "$.chosen_form"
    assert _snap(root) == before
    ch = _choose(core, root, sid, "longform")
    assert (ch["step"], ch["step_count"]) == (2, 2)
    st = _start(core, root, sid, "sample", sample_id="sample_longform_cost_brief")
    assert (st["step"], st["step_count"], st["step_total"]) == (3, 3, 3)
    assert st["state"]["step_count"] == 3 and st["state"]["status"] == "created"
    assert [h["action"] for h in st["state"]["history"]] == ["new", "choose", "start"]
    # 重复 start 不虚增 step_count
    again = _start(core, root, sid, "sample", sample_id="sample_longform_cost_brief")
    assert again["already"] is True and again["state"]["step_count"] == 3 and again["state_digest"] == st["state_digest"]
    # 没有任何 step_count >3 的路径
    sid2 = _new(core, root, at="2026-12-17T19:44:00+08:00")["state"]["id"]
    _choose(core, root, sid2, "longform")
    _choose(core, root, sid2, "cards")
    _choose(core, root, sid2, "qa")
    assert _ok(core, "start-show", {"root": str(root), "id": sid2})["step_count"] == 2
    back = _ok(core, "start-back", {"root": str(root), "id": sid2, "confirm": True, "at": AT})
    assert (back["step"], back["step_count"]) == (1, 1)


# ---------------------------------------------------------------- Q7

def test_q07_sample_path_real_order_real_can_build(core, tmp_path):
    root = tmp_path / "root"
    res = _sample_flow(core, root, "longform", "sample_longform_cost_brief")
    oid = res["order_id"]
    order = res["order"]
    _jsonschema("nf-production-order", order)
    p = root / "orders" / f"{oid}.json"
    assert p.is_file()
    on_disk = json.loads(p.read_text(encoding="utf-8"))
    assert on_disk == order and order["id"] == oid
    assert order["delivery_form"]["id"] == "longform" and order["delivery_form"]["form_digest"]
    assert order["form_origin"]["kind"] in ("form_template_start", "form_sample_open")
    assert order["form_origin"]["form_id"] == "longform"
    assert res["order_path"] == res["rel_path"] == f"orders/{oid}.json"
    assert oid == "po_sample-longform-cost"
    chk = _ok(core, "order-check", {"order": order})
    assert chk["valid"] is True and chk["state"] == "draft" and chk["delivery_form"]["id"] == "longform"
    assert chk["canonical_digest"] == res["order_digest"] == res["state"]["order_digest"]
    cb = res["can_build"]
    assert cb["evaluated"] is True and cb["verdict"] == "can_build" and cb["passed"] is True and cb["can_build"] is True
    assert cb["blocker_count"] == 0 and cb["blockers"] == [] and cb["reasons"] == []
    assert cb["witness_present"] is True and len(cb["can_build_digest"]) == 64
    assert res["state"]["can_build"] == cb
    # 独立调用同一真实 can-build（plan/inventory/delivery 来自 V6-34 样例）→ 同 verdict/digest/witness，非假声明
    sample = _ok(core, "form-sample-show", {"root": str(root), "id": "sample_longform_cost_brief"})["sample"]
    indep = _ok(core, "order-can-build", {"order": order, "plan": sample["build"]["plan"],
                                         "inventory": sample["build"]["inventory"],
                                         "delivery": sample["build"]["delivery"], "root": str(root)})
    assert indep["verdict"] == "can_build" and indep["witness"] is not None
    assert indep["can_build_digest"] == cb["can_build_digest"]
    assert indep["blockers"] == []
    # 三个内置样例都可装配（cards/qa 也真）
    for form, sid in (("cards", "sample_cards_cost_cards"), ("qa", "sample_qa_cost_faq")):
        r = _sample_flow(core, root, form, sid, at=AT)
        assert r["can_build"]["verdict"] == "can_build" and r["can_build"]["passed"] is True
        assert r["order"]["delivery_form"]["id"] == form and r["order_id"].startswith("po_sample-")


# ---------------------------------------------------------------- Q8

def test_q08_template_blank_real_draft_no_fake_assemblable(core, tmp_path):
    root = tmp_path / "root"
    # template
    sid = _new(core, root, at="2026-12-17T19:45:00+08:00")["state"]["id"]
    _choose(core, root, sid, "cards", at=AT)
    t = _start(core, root, sid, "template", template_id="tmpl_cards_start")
    _jsonschema("nf-production-order", t["order"])
    oid = t["order_id"]
    assert oid == f"po_st-{sid[len('start_'):]}"
    assert t["order_path"] == f"orders/{oid}.json" and (root / "orders" / f"{oid}.json").is_file()
    assert t["order"]["id"] == oid and t["order"]["delivery_form"]["id"] == "cards"
    assert t["order"]["delivery_form"]["snapshot"]["id"] == "cards"
    assert t["order"]["form_origin"]["form_id"] == "cards"
    assert _ok(core, "order-check", {"order": t["order"]})["valid"] is True
    cb = t["can_build"]
    assert cb["evaluated"] is False and cb["passed"] is False and cb["can_build"] is False
    assert cb["verdict"] == "not_evaluated" and "can_build_digest" not in cb and "witness_present" not in cb
    assert cb["blocker_count"] == len(cb["blockers"]) >= 1
    assert any(b["code"] == "missing_plan" and b["path"] == "$.build.plan" and b["fix"] for b in cb["blockers"])
    assert cb["fix"] and "can-build" in cb["fix"]
    # blank
    sid2 = _new(core, root, at="2026-12-17T19:46:00+08:00")["state"]["id"]
    _choose(core, root, sid2, "qa", at=AT)
    b = _start(core, root, sid2, "blank", title="空白单不是可装配声明")
    _jsonschema("nf-production-order", b["order"])
    oid2 = b["order_id"]
    assert oid2 == f"po_st-{sid2[len('start_'):]}"
    assert b["order"]["id"] == oid2 and b["order"]["title"] == "空白单不是可装配声明"
    assert b["order"]["state"] == "draft" and b["order"]["delivery_form"]["id"] == "qa"
    assert (root / "orders" / f"{oid2}.json").is_file()
    assert _ok(core, "order-check", {"order": b["order"]})["valid"] is True
    cb2 = b["can_build"]
    assert cb2["evaluated"] is False and cb2["verdict"] == "not_evaluated" and cb2["passed"] is False and cb2["can_build"] is False
    assert any(bl["code"] == "missing_plan" for bl in cb2["blockers"]) and cb2["fix"]
    # 不同 state 派生不同 order id；互不覆盖
    sid3 = _new(core, root, at="2026-12-17T19:47:00+08:00")["state"]["id"]
    _choose(core, root, sid3, "qa", at=AT)
    b3 = _start(core, root, sid3, "blank", title="第二张空白单")
    assert b3["order_id"] != oid2 and (root / "orders" / f"{oid2}.json").is_file()


# ---------------------------------------------------------------- Q9

def test_q09_custom_domain_form_full_path(core, tmp_path):
    root = tmp_path / "root"
    info = _install_pack(core, root, "memo_pack", "brief_memo", with_template=True, with_sample=True)
    opts = _ok(core, "start-options", {"root": str(root)})
    bm = next(o for o in opts["options"] if o["form_id"] == "brief_memo")
    assert bm["has_template"] and bm["has_sample"] and bm["template_ids"] == [info["tmpl_id"]] and bm["sample_ids"] == [info["sample_id"]]
    # sample 路径（域包新形态）
    sid = _new(core, root, at="2026-12-17T19:48:00+08:00")["state"]["id"]
    ch = _choose(core, root, sid, "brief_memo", at=AT)
    assert ch["chosen_form"]["form_digest"] == info["form_digest"]
    assert [t["id"] for t in ch["choices"]["templates"]] == [info["tmpl_id"]]
    assert [s["id"] for s in ch["choices"]["samples"]] == [info["sample_id"]]
    assert ch["choices"]["missing"] == []
    s = _start(core, root, sid, "sample", sample_id=info["sample_id"])
    assert s["order_id"] == info["order_id"] and s["order"]["delivery_form"]["id"] == "brief_memo"
    assert s["can_build"]["verdict"] == "can_build" and s["can_build"]["passed"] is True
    assert (root / "orders" / f"{info['order_id']}.json").is_file()
    # template 路径（同一自定义形态，真实 draft）
    sid2 = _new(core, root, at="2026-12-17T19:49:00+08:00")["state"]["id"]
    _choose(core, root, sid2, "brief_memo", at=AT)
    t = _start(core, root, sid2, "template", template_id=info["tmpl_id"])
    assert t["order"]["delivery_form"]["id"] == "brief_memo" and t["order"]["form_origin"]["template_id"] == info["tmpl_id"]
    assert t["order"]["state"] == "draft" and t["can_build"]["verdict"] == "not_evaluated"
    # 自定义形态的 step 口径与内置一致：3 步、step_count=3
    assert (t["step"], t["step_count"], t["step_total"]) == (3, 3, 3)
    # 内置三形仍在（不是替换）
    ids = {o["form_id"] for o in opts["options"]}
    assert {"longform", "cards", "qa"} <= ids


# ---------------------------------------------------------------- Q10

def test_q10_back_and_rechoose_before_create(core, tmp_path):
    root = tmp_path / "root"
    sid = _new(core, root)["state"]["id"]
    # step1 back 幂等（已在 step1）
    b0 = _ok(core, "start-back", {"root": str(root), "id": sid, "confirm": True, "at": AT})
    assert b0["already"] is True and b0["step"] == 1 and b0["step_count"] == 1
    ch = _choose(core, root, sid, "longform")
    back = _ok(core, "start-back", {"root": str(root), "id": sid, "confirm": True, "at": AT})
    assert back["already"] is False and back["step"] == 1 and back["step_count"] == 1
    st = back["state"]
    assert st["chosen_form"] is None and st["choices"] is None and st["start_kind"] is None
    last = st["history"][-1]
    assert last["action"] == "back" and last["from_step"] == 2 and last["to_step"] == 1
    assert last["replaced_form"]["form_id"] == "longform"
    # 原 choose 记录仍保留；back 后可以重选其他形态并完成
    assert [h["action"] for h in st["history"]] == ["new", "choose", "back"]
    ch2 = _choose(core, root, sid, "cards")
    assert ch2["chosen_form"]["form_id"] == "cards" and ch2["step"] == 2
    t = _start(core, root, sid, "template", template_id="tmpl_cards_start")
    assert t["order"]["delivery_form"]["id"] == "cards"
    # 已创建后不能 back / 换形态
    before = _snap(root)
    e = _fail(core, "start-back", {"root": str(root), "id": sid, "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-009" and e["path"] == "$.status"
    e = _fail(core, "start-choose", {"root": str(root), "id": sid, "form_id": "longform", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-009" and e["path"] == "$.status"
    assert _snap(root) == before


# ---------------------------------------------------------------- Q11

def test_q11_resume_idempotent_no_duplicate(core, tmp_path):
    root = tmp_path / "root"
    ns = _new(core, root, at="2026-12-17T19:50:00+08:00")
    sid = ns["state"]["id"]
    d1 = ns["state_digest"]
    sh1 = _ok(core, "start-show", {"root": str(root), "id": sid})
    cli_sh = _cli_ok("start", "show", sid, "--root", str(root))
    cli_res = _cli_ok("start", "resume", sid, "--root", str(root))
    assert sh1["state_digest"] == cli_sh["state_digest"] == cli_res["state_digest"] == d1
    assert sh1["state"] == cli_sh["state"] == cli_res["state"]
    assert any("start choose" in n for n in cli_res["next"])
    ch = _choose(core, root, sid, "longform", at="2026-12-17T19:50:01+08:00")
    d2 = ch["state_digest"]
    assert d2 != d1
    sh2 = _cli_ok("start", "resume", sid, "--root", str(root))
    assert sh2["state_digest"] == d2 and sh2["step"] == 2
    assert any("--kind sample" in n for n in sh2["next"]) and any("--kind template" in n for n in sh2["next"])
    assert any("--kind blank" in n for n in sh2["next"])
    st = _start(core, root, sid, "sample", sample_id="sample_longform_cost_brief", at="2026-12-17T19:50:02+08:00")
    d3 = st["state_digest"]
    order_file = root / "orders" / f"{st['order_id']}.json"
    h_before = _sha_file(order_file)
    orders_before = sorted(p.name for p in (root / "orders").glob("*"))
    # 重复 start（同参数，核心与 CLI）→ already=true，同 order_id/state_digest；不重复建单
    again = _start(core, root, sid, "sample", sample_id="sample_longform_cost_brief", at="2026-12-17T19:59:00+08:00")
    assert again["already"] is True and again["order_id"] == st["order_id"] and again["state_digest"] == d3
    assert again["step_count"] == 3 and again["state"]["order_id"] == st["order_id"]
    cli_again = _cli_ok("start", "start", sid, "--kind", "sample", "--sample", "sample_longform_cost_brief",
                        "--root", str(root), "--confirm", "--json")
    assert cli_again["already"] is True and cli_again["order_id"] == st["order_id"] and cli_again["state_digest"] == d3
    assert sorted(p.name for p in (root / "orders").glob("*")) == orders_before
    assert _sha_file(order_file) == h_before
    assert len(list((root / "start-states").glob("*.json"))) == 1
    assert _ok(core, "start-show", {"root": str(root), "id": sid})["state_digest"] == d3
    # 重复 show/resume 稳定，不写盘
    snap = _snap(root)
    assert _cli_ok("start", "resume", sid, "--root", str(root))["state_digest"] == d3
    assert _snap(root) == snap
    # 已创建后换起点/形态参数 → NF-ST-013 零写
    before = _snap(root)
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "blank", "title": "换一个", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-013" and e["path"] == "$.kind"
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "sample", "sample_id": "sample_cards_cost_cards", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-013"
    assert _snap(root) == before


# ---------------------------------------------------------------- Q12

def test_q12_errors_zero_write_matrix(core, tmp_path):
    root = tmp_path / "root"
    # new 缺 confirm → NF-ST-007 且完全不建目录
    e = _fail(core, "start-new", {"root": str(root)})
    assert e["code"] == "NF-ST-007" and e["path"] == "$.confirm"
    assert not root.exists()
    # 非法 state id / 路径穿越 → NF-ST-001；不存在 → NF-ST-002；零写
    e = _fail(core, "start-new", {"root": str(root), "confirm": True, "id": "../evil", "at": AT})
    assert e["code"] == "NF-ST-001" and e["path"] == "$.id"
    e = _fail(core, "start-show", {"root": str(root), "id": "../evil"})
    assert e["code"] == "NF-ST-001" and e["path"] == "$.id"
    e = _fail(core, "start-show", {"root": str(root), "id": "start_missing_0000"})
    assert e["code"] == "NF-ST-002" and e["path"] == "$.id"
    assert not (root / "start-states").exists() or not list((root / "start-states").glob("*.json"))
    ns = _new(core, root, at=AT)
    sid = ns["state"]["id"]
    # new 显式重复 id → NF-ST-018 不覆盖
    before = _snap(root)
    e = _fail(core, "start-new", {"root": str(root), "confirm": True, "id": sid, "at": AT})
    assert e["code"] == "NF-ST-018" and e["path"] == "$.id"
    assert _snap(root) == before
    # choose 缺 confirm / 未知 form → 零写
    e = _fail(core, "start-choose", {"root": str(root), "id": sid, "form_id": "longform", "at": AT})
    assert e["code"] == "NF-ST-007"
    e = _fail(core, "start-choose", {"root": str(root), "id": sid, "form_id": "ghost", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-004"
    assert _snap(root) == before
    # 锁占用 → NF-ST-016 零写
    lock = root / "start-states" / f"{sid}.lock"
    lock.write_text("{}", encoding="utf-8")
    before_lock = _snap(root)
    e = _fail(core, "start-choose", {"root": str(root), "id": sid, "form_id": "longform", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-016" and e["path"] == "$.id"
    assert _snap(root) == before_lock
    lock.unlink()
    # 正常 choose longform
    _choose(core, root, sid, "longform", at=AT)
    mid = _snap(root)
    # 缺 confirm / bad kind / 缺 selector / 未知 selector / 跨形态 / 缺 title → 各自错误码，零写
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "sample", "sample_id": "sample_longform_cost_brief", "at": AT})
    assert e["code"] == "NF-ST-007"
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "bogus", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-006" and e["path"] == "$.kind"
    assert _snap(root) == mid
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "sample", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-012" and e["path"] == "$.sample_id"
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "sample", "sample_id": "sample_cards_cost_cards", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-012" and e["path"] == "$.sample_id"
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "sample", "sample_id": "sample_nope", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-012" and e["path"] == "$.sample_id"
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "template", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-012" and e["path"] == "$.template_id"
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "template", "template_id": "tmpl_cards_start", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-012" and e["path"] == "$.template_id"
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "blank", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-015" and e["path"] == "$.title"
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "blank", "title": "   ", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-015"
    e = _fail(core, "start-back", {"root": str(root), "id": sid, "at": AT})
    assert e["code"] == "NF-ST-007"
    assert _snap(root) == mid
    # 目标订单已存在且不匹配 → NF-ST-014，不覆盖，state 仍 open 未 created
    oid = "po_st-" + sid[len("start_"):]
    conflict = {"schema": "nf-production-order/1", "id": oid, "title": "别人的订单"}
    _write(root / "orders" / f"{oid}.json", conflict)
    before_conflict = _snap(root)
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "blank", "title": "我的空白单", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-014" and e["path"] == "$.id"
    assert _snap(root) == before_conflict
    assert json.loads((root / "orders" / f"{oid}.json").read_text(encoding="utf-8")) == conflict
    st = _ok(core, "start-show", {"root": str(root), "id": sid})["state"]
    assert st["status"] == "open" and st["step"] == 2 and st["order_id"] is None
    # 坏 state / 被改 state → NF-ST-003 零写
    p = root / "start-states" / f"{sid}.json"
    good_bytes = p.read_bytes()
    cur = json.loads(good_bytes.decode("utf-8")); cur["chosen_form"]["form_id"] = "qa"
    p.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
    tampered = _snap(root)
    for op, req in (("start-show", {"root": str(root), "id": sid}),
                    ("start-choose", {"root": str(root), "id": sid, "form_id": "qa", "confirm": True, "at": AT}),
                    ("start-start", {"root": str(root), "id": sid, "kind": "blank", "title": "x", "confirm": True, "at": AT})):
        e = _fail(core, op, req)
        assert e["code"] == "NF-ST-003", (op, e)
    assert _snap(root) == tampered
    p.write_bytes(good_bytes)
    # 非 open 状态直接 start：手工造合法 blocked state（重算 digest）→ NF-ST-009
    blocked = json.loads(good_bytes.decode("utf-8"))
    blocked["status"] = "blocked"; blocked.pop("state_digest")
    blocked["state_digest"] = _digest(blocked)
    bsid = "start_blocked_case"
    blocked["id"] = bsid; blocked.pop("state_digest"); blocked["state_digest"] = _digest(blocked)
    _write(root / "start-states" / f"{bsid}.json", blocked)
    before_blocked = _snap(root)
    e = _fail(core, "start-start", {"root": str(root), "id": bsid, "kind": "blank", "title": "x", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-009" and e["path"] == "$.status"
    assert _snap(root) == before_blocked
    # 修复冲突后（删除我们制造的 conflict）可正常完成：错误不破坏 state
    (root / "orders" / f"{oid}.json").unlink()
    ok = _start(core, root, sid, "blank", title="我的空白单", at=AT)
    assert ok["order_id"] == oid and ok["order"]["delivery_form"]["id"] == "longform"
    # 已有 created 但坏 kind 仍是 NF-ST-006（不当作 already）
    e = _fail(core, "start-start", {"root": str(root), "id": sid, "kind": "bogus", "confirm": True, "at": AT})
    assert e["code"] == "NF-ST-006"


# ---------------------------------------------------------------- Q13

def test_q13_permissions_and_three_surfaces(core, tmp_path):
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    ents = {e["name"]: e for e in reg["entries"]}
    for name in ("start-options", "start-show"):
        e = ents[name]
        assert e["annotations"]["readOnlyHint"] is True and e["consent_required"] is False
        assert e["side_effect"] == "none" and e["capability"] is None
    for name in ("start-new", "start-choose", "start-back", "start-start"):
        e = ents[name]
        assert e["annotations"]["readOnlyHint"] is False and e["consent_required"] is True
        assert e["side_effect"] == "fs_write" and e["capability"] == "edit"
        assert e["examples"] and any("output" in ex for ex in e["examples"]), name
        assert not any(x["name"].endswith("-input-shape") for x in e["examples"])
    mcp = json.loads((REPO / "app" / "mcp-capability-tools.json").read_text(encoding="utf-8"))
    mtools = {t["name"]: t for t in mcp.get("tools", mcp.get("entries", []))} if isinstance(mcp, dict) else {}
    if not mtools and isinstance(mcp, list):
        mtools = {t["name"]: t for t in mcp}
    for name in ("start-options", "start-show", "start-new", "start-choose", "start-back", "start-start"):
        assert name in mtools, (name, list(mtools)[:5])
    tools_doc = json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))
    optools = {o["name"]: o for o in tools_doc["ops"]}
    for name in ("start-options", "start-show"):
        assert optools[name]["side_effect"] == "none"
    for name in ("start-new", "start-choose", "start-back", "start-start"):
        assert optools[name]["side_effect"] == "fs_write"
    # CLI / core 同 options_digest + state_digest；CLI 写走 confirm
    root = tmp_path / "root"
    core_opts = _ok(core, "start-options", {"root": str(root)})
    cli_opts = _cli_ok("start", "options", "--root", str(root))
    assert core_opts["options_digest"] == cli_opts["options_digest"] and core_opts["options"] == cli_opts["options"]
    # CLI new 无 confirm → NF-ST-007 零写
    e = _cli_err("start", "new", "--root", str(root))
    assert e["code"] == "NF-ST-007" and e["path"] == "$.confirm"
    assert not (root / "start-states").exists()
    ns = _cli_ok("start", "new", "--root", str(root), "--confirm", "--id", "start_cli_parity", "--at", AT)
    sid = ns["state"]["id"]
    cs = _ok(core, "start-show", {"root": str(root), "id": sid})
    assert cs["state_digest"] == ns["state_digest"] and cs["state"] == ns["state"]
    ch = _cli_ok("start", "choose", sid, "--form", "longform", "--root", str(root), "--confirm", "--at", AT)
    cs2 = _ok(core, "start-show", {"root": str(root), "id": sid})
    assert cs2["state_digest"] == ch["state_digest"] and cs2["chosen_form"]["form_id"] == "longform"
    st = _cli_ok("start", "start", sid, "--kind", "sample", "--sample", "sample_longform_cost_brief",
                 "--root", str(root), "--confirm", "--at", AT)
    cs3 = _ok(core, "start-show", {"root": str(root), "id": sid})
    assert cs3["state_digest"] == st["state_digest"] and cs3["order_id"] == st["order_id"] == "po_sample-longform-cost"
    assert cs3["can_build"]["verdict"] == "can_build"
    assert cs3["state"]["can_build"]["can_build_digest"] == st["can_build"]["can_build_digest"]
    # 另一 state 走 CLI back（写）并保持核心 digest 一致
    ns2 = _cli_ok("start", "new", "--root", str(root), "--confirm", "--id", "start_cli_back", "--at", AT)
    chb = _cli_ok("start", "choose", ns2["state"]["id"], "--form", "cards", "--root", str(root), "--confirm", "--at", AT)
    bb = _cli_ok("start", "back", ns2["state"]["id"], "--root", str(root), "--confirm", "--at", AT)
    assert bb["step"] == 1 and bb["state"]["chosen_form"] is None
    csb = _ok(core, "start-show", {"root": str(root), "id": ns2["state"]["id"]})
    assert csb["state_digest"] == bb["state_digest"] and csb["state"]["history"][-1]["replaced_form"]["form_id"] == "cards"
    # MCP 只读面由 registry 动态生成，写面有 capability+consent；Studio 静态面同 op（见 Q14）
    for name in ("start-new", "start-choose", "start-back", "start-start"):
        assert ents[name]["input_schema"]["properties"]["confirm"]["type"] == "boolean"
        assert "confirm" in ents[name]["input_schema"]["required"]
    # 不联网、不 eval：源码静态检查（核心 start_state.rs 无网络/无命令执行/eval）
    src = (REPO / "app" / "core" / "src" / "start_state.rs").read_text(encoding="utf-8")
    for forbidden in ("Command::new", "TcpStream", "UdpSocket", "reqwest", "std::process::Command", "eval("):
        assert forbidden not in src, forbidden


# ---------------------------------------------------------------- Q14

def test_q14_studio_static_accessibility(core, tmp_path):
    app = REPO / "app" / "windows" / "src" / "NFStudio.App"
    core_dir = REPO / "app" / "windows" / "src" / "NFStudio.App.Core"
    svc = (core_dir / "StartService.cs").read_text(encoding="utf-8")
    xaml = (app / "Pages" / "StartPage.xaml").read_text(encoding="utf-8")
    cs = (app / "Pages" / "StartPage.xaml.cs").read_text(encoding="utf-8")
    for op in ("start-options", "start-new", "start-choose", "start-back", "start-start", "start-show"):
        assert op in svc, op
    assert "按形态起步" in xaml and "按形态起步" in cs
    # 三步进度 1/3、2/3、3/3；返回/恢复/已创建提示
    for token in ("1/3", "2/3", "3/3"):
        assert token in (xaml + cs), token
    for token in ("返回", "恢复", "已创建", "确认"):
        assert token in (xaml + cs), token
    # 键盘/AccessKey/Tab/Enter + 读屏 AutomationProperties.Name + LiveSetting；不只颜色（状态文字）
    assert "AutomationProperties.Name" in xaml and "AutomationProperties.LiveSetting" in xaml
    assert "AccessKey" in xaml and "KeyDown" in xaml and "TabIndex" in xaml
    assert "Foreground" in xaml  # 颜色只作辅助，另有文字状态
    # 首屏只列形态（服务调 start-options），选后调 start-choose；无 persona/industry/role 选择
    assert "start-options" in svc and "StartNew" in svc and "StartChoose" in svc and "StartStart" in svc and "StartBack" in svc
    for forbidden in ("persona", "industry", "role", "人群", "行业", "岗位"):
        assert forbidden not in xaml, forbidden
        assert forbidden not in cs, forbidden
    # 导航接线：AppServices.Starts + MainWindow 按钮
    svc_app = "\n".join((app / n).read_text(encoding="utf-8") for n in ("AppServices.cs", "ServiceGraphBuilder.cs", "ServiceCatalog.cs"))
    main = (app / "MainWindow.xaml").read_text(encoding="utf-8")
    main_cs = (app / "MainWindow.xaml.cs").read_text(encoding="utf-8")
    assert "StartService" in svc_app and "Starts" in svc_app and "new StartService" in svc_app
    assert "StartPage" in main_cs and "OnStart" in main_cs
    assert "按形态起步" in main and "OnStart" in main


# ---------------------------------------------------------------- 性能

def _p95(xs):
    ys = sorted(xs)
    return ys[int(0.95 * (len(ys) - 1))]


def test_performance_budgets_100_forms(core, tmp_path):
    root = tmp_path / "root"
    inst = root / "domain_packs" / "installed" / "big_pack"
    for i in range(97):
        fid = f"f{i:03d}"
        _write(inst / "forms" / f"{fid}.json", _form_doc(fid, title=f"形态 {i}"))
    _catalog_put(root, "big_pack", "1.0.0", "b" * 64, title="100 forms perf pack")
    # 预热 + 100 forms options 列表预算 ≤100ms
    _ok(core, "start-options", {"root": str(root)})
    options_last = {}

    def _options_round():
        inner = []
        for _ in range(10):
            t0 = time.perf_counter(); res = _ok(core, "start-options", {"root": str(root)}); inner.append((time.perf_counter() - t0) * 1000)
        options_last["res"] = res
        return inner

    perf_results = perf_gate.measure(_options_round, [
        {"id": "v6_36.start_options.p95", "budget_ms": 100.0, "metric": "p95"},
    ])
    assert len(options_last["res"]["options"]) == 100
    # new/choose/start 单次 ≤300ms（sample 真实建单+can-build）
    root2 = tmp_path / "root2"
    def one():
        ns = _ok(core, "start-new", {"root": str(root2), "confirm": True})
        _ok(core, "start-choose", {"root": str(root2), "id": ns["state"]["id"], "form_id": "longform", "confirm": True})
        return _ok(core, "start-start", {"root": str(root2), "id": ns["state"]["id"], "kind": "sample", "sample_id": "sample_longform_cost_brief", "confirm": True})
    one()

    def _start_sequence(which):
        picked = []
        for _ in range(6):
            t0 = time.perf_counter(); ns = _ok(core, "start-new", {"root": str(root2), "confirm": True}); new_ms = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter(); _ok(core, "start-choose", {"root": str(root2), "id": ns["state"]["id"], "form_id": "longform", "confirm": True}); choose_ms = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter(); r = _ok(core, "start-start", {"root": str(root2), "id": ns["state"]["id"], "kind": "sample", "sample_id": "sample_longform_cost_brief", "confirm": True}); start_ms = (time.perf_counter() - t0) * 1000
            assert r["can_build"]["verdict"] == "can_build"
            if which == "new":
                picked.append(new_ms)
            elif which == "choose":
                picked.append(choose_ms)
            else:
                picked.append(start_ms)
        return picked

    for which in ("new", "choose", "start"):
        perf_results += perf_gate.measure(lambda which=which: _start_sequence(which), [
            {"id": f"v6_36.start_{which}.p95", "budget_ms": 300.0, "metric": "p95"},
        ])
    perf_gate.enforce(perf_results)
