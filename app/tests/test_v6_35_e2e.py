"""V6-35 形态投影声明（无代码）：S1–S5 验收（14 道 + 坏 spec/未知 form/unit/不安全模板/冲突/权限/性能）。

运行：python -m pytest app/tests/test_v6_35_e2e.py -q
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

AT = "2026-12-17T19:00:00+08:00"
AT2 = "2026-12-17T19:10:00+08:00"
AT3 = "2026-12-17T19:20:00+08:00"
SCHEMA_DIR = REPO / "app" / "schema"
VALID_DIR = REPO / "app" / "fixtures" / "schema" / "valid"
INVALID_DIR = REPO / "app" / "fixtures" / "schema" / "invalid"
SPECS_DIR = REPO / "app" / "fixtures" / "projection-specs"
STMT = "采用批处理后，单件处理成本下降 32%。"
STMT2 = "采用批处理后，单件处理成本下降 41%。"
CSV1 = "region,amount,qty\neast,50,5\nwest,70,7\nnorth,20,2\n"

READ_OPS = ["projection-spec-validate", "projection-spec-show", "projection-spec-list", "projection-spec-preview"]
WRITE_OPS = ["projection-spec-apply"]


# ------------------------------------------------------------------ helpers


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(obj_or_text) -> str:
    text = obj_or_text if isinstance(obj_or_text, str) else _canon(obj_or_text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _spec_digest(spec: dict) -> str:
    c = copy.deepcopy(spec)
    c.pop("spec_digest", None)
    return _sha(c)


def _jsonschema(name: str, doc) -> None:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    errs = sorted(jsonschema.Draft202012Validator(schema).iter_errors(doc), key=lambda e: list(e.absolute_path))
    assert errs == [], f"{name} schema 不合法: {[e.message for e in errs]}"


def _call(core: Path, op: str, req: dict) -> dict:
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    p = subprocess.run([str(core), op, "--in", "-"], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False)
    return json.loads(p.stdout.decode("utf-8"))


def _ok(core: Path, op: str, req: dict) -> dict:
    env = _call(core, op, req)
    assert env["exit"] == 0, env
    return env["result"]


def _err(core: Path, op: str, req: dict, code: str | None = None) -> dict:
    env = _call(core, op, req)
    assert env["exit"] != 0 and env["ok"] is False, env
    assert env["error"] and env["error"].get("message") and env["error"].get("fix"), env
    assert env["error"].get("path"), env
    if code is not None:
        assert env["error"]["code"] == code, env
    return env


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


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _fixture(name: str) -> dict:
    return json.loads((SPECS_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _issues_codes(v: dict) -> set[str]:
    return {i.get("code") for i in v.get("issues") or []}


def _has_issue(v: dict, code: str, path_part: str | None = None) -> dict:
    for it in v.get("issues") or []:
        if it.get("code") == code and (path_part is None or path_part in str(it.get("path"))):
            assert it.get("message") and it.get("fix"), it
            return it
    raise AssertionError(f"缺 issue {code} path~{path_part}: {v.get('issues')}")


def _mk_point(core: Path, root: Path, statement: str, title: str, *, labels=None, at: str = AT) -> dict:
    src = root / f"src-{abs(hash(title)) % 100000}.md"
    src.write_text("证据摘录。\n", encoding="utf-8")
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    payload = {"root": str(root), "title": title, "statement": statement,
               "source": {"input_refs": [{"kind": "file", "id": src.name, "digest": digest, "locator": src.name}]},
               "confirm": True, "at": at, "by": "tester"}
    if labels:
        payload["labels"] = labels
    r = _ok(core, "point-create", payload)
    assert r["point"]["statement"] == statement
    return r["point"]


def _mk_numbers(core: Path, root: Path) -> tuple[str, str]:
    contract = {
        "schema": "nf-dataset-contract/1", "id": "sales_contract", "title": "销售", "version": "1.0.0",
        "columns": [{"name": "region", "type": "string", "required": True}, {"name": "amount", "type": "number"},
                    {"name": "qty", "type": "integer", "required": True, "minimum": 1}],
        "primary_key": ["region"],
    }
    _ok(core, "dataset-contract-register", {"root": str(root), "contract": contract, "confirm": True, "at": AT, "by": "tester"})
    _ok(core, "dataset-import", {"root": str(root), "contract_id": "sales_contract", "text": CSV1, "format": "csv",
                                 "source_name": "sales.csv", "slot": "sales", "confirm": True, "at": AT, "by": "tester"})
    prec = {"decimals": 0, "scale": "decimal", "rounding": "half_up", "grouping": False}
    r1 = _ok(core, "number-save", {"root": str(root), "slot": "sales", "name": "total",
                                   "formula": {"op": "sum", "column": "amount", "precision": prec}, "confirm": True, "at": AT, "by": "tester"})
    prec2 = {"decimals": 1, "scale": "decimal", "rounding": "half_up", "grouping": False}
    r2 = _ok(core, "number-save", {"root": str(root), "slot": "sales", "name": "total_kg",
                                   "formula": {"op": "sum", "column": "amount", "precision": prec2,
                                               "quantity": {"unit": "kg", "locale": "en-US"}}, "confirm": True, "at": AT, "by": "tester"})
    assert r1["result"]["display"] == "140" and r2["result"]["display"] == "140.0 kg", (r1["result"], r2["result"])
    return r1["id"], r2["id"]


def _setup(core: Path, root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    pt = _mk_point(core, root, STMT, "成本结论", labels=["成本"])
    num, num_q = _mk_numbers(core, root)
    return {"root": root, "pt": pt, "pt_id": pt["id"], "num": num, "num_q": num_q,
            "sources": [{"id": "src_cost", "kind": "point_unit", "ref": pt["id"]},
                        {"id": "src_num", "kind": "computed_number", "ref": num},
                        {"id": "src_qty", "kind": "quantity", "ref": num_q}]}


def _preview(core: Path, ctx: dict, spec: dict, sources=None, **kw) -> dict:
    req = {"root": str(ctx["root"]), "spec": spec, "sources": sources if sources is not None else ctx["sources"]}
    req.update(kw)
    return _ok(core, "projection-spec-preview", req)


def _apply(core: Path, ctx: dict, spec: dict, sources=None, **kw) -> dict:
    req = {"root": str(ctx["root"]), "spec": spec, "sources": sources if sources is not None else ctx["sources"],
           "confirm": True, "at": kw.pop("at", AT), "by": kw.pop("by", "tester")}
    req.update(kw)
    return _ok(core, "projection-spec-apply", req)


def _form_doc(form_id: str, title: str = "案例简报") -> dict:
    return {
        "schema": "nf-delivery-form/1", "id": form_id, "title": title, "version": "1.0.0",
        "units": [
            {"id": "title", "kind": "title", "required": True, "order": 1, "min": 1, "max": 1},
            {"id": "summary", "kind": "summary", "required": True, "order": 2, "min": 1},
            {"id": "sources", "kind": "claim_refs", "required": True, "order": 3, "min": 1},
        ],
        "required_units": ["title", "summary", "sources"], "order": ["title", "summary", "sources"],
        "target_formats": ["md"], "checks": ["required_units", "ordered_units", "target_formats_supported"],
    }


# ------------------------------------------------------------------ Q1 schema / digest / builtin

def test_q1_spec_schema_fixtures_digest_and_builtin(core, tmp_path):
    for f in (VALID_DIR / "nf-projection-spec").glob("*.json"):
        _jsonschema("nf-projection-spec", json.loads(f.read_text(encoding="utf-8")))
    bad = list((INVALID_DIR / "nf-projection-spec").glob("*.json"))
    assert len(bad) >= 2
    for f in bad:
        schema = json.loads((SCHEMA_DIR / "nf-projection-spec.schema.json").read_text(encoding="utf-8"))
        assert list(jsonschema.Draft202012Validator(schema).iter_errors(json.loads(f.read_text(encoding="utf-8")))), f
    spec = _fixture("spec_core_three")
    _jsonschema("nf-projection-spec", spec)
    v = _ok(core, "projection-spec-validate", {"root": str(tmp_path / "r0"), "spec": spec})
    assert v["valid"] is True and v["error_count"] == 0 and v["rules_count"] == 5
    assert v["spec_id"] == "spec_core_three" and v["spec_digest"] == _spec_digest(spec)
    assert v["allowed_placeholders"] == {
        "point_unit": ["id", "title", "label", "statement", "version"],
        "computed_number": ["id", "value", "display", "unit"],
        "quantity": ["value", "display", "unit", "locale"]}
    # spec_digest 可复算：声明正确的 digest → valid；篡改 template 而不重签 → NF-PSPEC-012
    signed = copy.deepcopy(spec); signed["spec_digest"] = _spec_digest(spec)
    assert _ok(core, "projection-spec-validate", {"root": str(tmp_path / "r0"), "spec": signed})["valid"] is True
    tampered = copy.deepcopy(signed); tampered["rules"][0]["template"] = "{title}: {statement}"
    tv = _ok(core, "projection-spec-validate", {"root": str(tmp_path / "r0"), "spec": tampered})
    assert tv["valid"] is False and _has_issue(tv, "NF-PSPEC-012", "spec_digest")["path"] == "$.spec_digest"
    # builtin list/show
    listing = _ok(core, "projection-spec-list", {"root": str(tmp_path / "r0")})
    ids = {s["id"] for s in listing["specs"]}
    assert {"spec_core_three", "spec_longform_compact"} <= ids and listing["count"] >= 2 and listing["invalid_count"] == 0
    sh = _ok(core, "projection-spec-show", {"root": str(tmp_path / "r0"), "id": "spec_core_three"})
    assert sh["found"] is True and sh["valid"] is True and sh["source"] == {"kind": "builtin", "path": "builtin/projection-specs/spec_core_three.json"}
    assert sh["spec_digest"] == v["spec_digest"]


# ------------------------------------------------------------------ Q2 invalid form/unit/path/placeholder → path/fix

def test_q2_invalid_refs_path_placeholder_conflicts_issue_path_fix(core, tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    base = _fixture("spec_core_three")

    def check(mut, code, path_part):
        s = copy.deepcopy(base)
        mut(s)
        v = _ok(core, "projection-spec-validate", {"root": str(root), "spec": s})
        assert v["valid"] is False, (code, v["issues"])
        return _has_issue(v, code, path_part)

    it = check(lambda s: s["rules"][0].__setitem__("form_id", "no_such_form"), "NF-PSPEC-004", "$.rules[0].form_id")
    assert "no_such_form" in it["message"]
    check(lambda s: s["rules"][0].__setitem__("unit_id", "no_such_unit"), "NF-PSPEC-005", "$.rules[0].unit_id")
    check(lambda s: s["rules"][0].__setitem__("path", "body.paragraph"), "NF-PSPEC-006", "$.rules[0].path")
    check(lambda s: s["rules"][0].__setitem__("path", "body.paragraph[index]"), "NF-PSPEC-006", "$.rules[0].path")
    check(lambda s: s["rules"][0].__setitem__("path", "body.paragraph[{index}][{index}]"), "NF-PSPEC-006", "$.rules[0].path")
    check(lambda s: s["rules"][0].__setitem__("path", "body[x].paragraph[{index}]"), "NF-PSPEC-006", "$.rules[0].path")
    check(lambda s: s["rules"][0].__setitem__("template", "{display}"), "NF-PSPEC-007", "$.rules[0].template")
    check(lambda s: s["rules"][0].__setitem__("template", "{statement"), "NF-PSPEC-008", "$.rules[0].template")
    check(lambda s: s["rules"][0].__setitem__("template", "x } y"), "NF-PSPEC-008", "$.rules[0].template")
    check(lambda s: s["rules"][1].__setitem__("id", "r_long"), "NF-PSPEC-003", "$.rules[1].id")
    def conflict(s):
        r2 = copy.deepcopy(s["rules"][0]); r2["id"] = "r_long_dup"; s["rules"].append(r2)
    check(conflict, "NF-PSPEC-010", "$.rules[5].path")
    check(lambda s: s["rules"][0].__setitem__("eval", "7*7"), "NF-PSPEC-001", "$")
    check(lambda s: s["rules"][0].__setitem__("source_kind", "markdown"), "NF-PSPEC-001", "$.rules[0].source_kind")
    check(lambda s: s.__setitem__("rules", []), "NF-PSPEC-001", "$.rules")
    # apply invalid spec → nonzero with path/fix, zero writes
    ctx = {"root": root}
    before = _tree(root)
    bad_spec = copy.deepcopy(base); bad_spec["rules"][0]["unit_id"] = "no_such_unit"
    env = _call(core, "projection-spec-apply", {"root": str(root), "spec": bad_spec, "confirm": True, "sources": [{"id": "p", "kind": "point_unit", "ref": "pt_0000000000000000"}], "at": AT, "by": "tester"})
    assert env["exit"] != 0 and env["error"]["code"] == "NF-PSPEC-005" and env["error"]["path"] == "$.rules[0].unit_id" and env["error"]["fix"]
    assert _tree(root) == before


# ------------------------------------------------------------------ Q3 unsafe templates rejected (no eval)

def test_q3_unsafe_templates_and_expressions_rejected_zero_write(core, tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    _ok(core, "projection-list", {"root": str(root)})  # root exists, zero write sanity
    before = _tree(root)
    base = _fixture("spec_core_three")
    unsafe = ["{{7*7}}", ('$' + '{7*7}'), "#{7*7}", "<%= 7*7 %>", "eval(__import__('os').system('id'))",
              "exec('print(1)')", "javascript:alert(1)", "\u0060id\u0060", "<script>alert(1)</script>", "<% system('x') %>"]
    for t in unsafe:
        s = copy.deepcopy(base); s["rules"][0]["template"] = t
        v = _ok(core, "projection-spec-validate", {"root": str(root), "spec": s})
        assert v["valid"] is False, t
        assert "NF-PSPEC-009" in _issues_codes(v), (t, v["issues"])
        pre = _ok(core, "projection-spec-preview", {"root": str(root), "spec": s, "sources": [{"id": "p", "kind": "point_unit", "ref": "pt_0000000000000000"}]})
        assert pre["valid"] is False and "NF-PSPEC-009" in _issues_codes(pre)
        env = _call(core, "projection-spec-apply", {"root": str(root), "spec": s, "sources": [{"id": "p", "kind": "point_unit", "ref": "pt_0000000000000000"}], "confirm": True, "at": AT})
        assert env["exit"] != 0 and env["error"]["code"] == "NF-PSPEC-009"
    assert _tree(root) == before
    # 合法纯文本里带中文/标点/白名单占位符可以通过（不误伤普通文本）
    s = copy.deepcopy(base); s["rules"][0]["template"] = "结论：{statement}（v{version}，{id}）\n——{title}"
    assert _ok(core, "projection-spec-validate", {"root": str(root), "spec": s})["valid"] is True


# ------------------------------------------------------------------ Q4 preview readonly deterministic + all three source kinds

def test_q4_preview_readonly_deterministic_and_three_kinds(core, tmp_path):
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    spec = _fixture("spec_core_three")
    before = _tree(root)
    p1 = _preview(core, ctx, spec)
    p2 = _preview(core, ctx, spec)
    assert _tree(root) == before, "preview 必须零写盘"
    assert p1["valid"] is True and p1["writes"] == 0 and p1["read_only"] is True
    assert p1["graph_digest"] == p2["graph_digest"] and p1["preview_digest"] == p2["preview_digest"]
    assert p1["placements"] == p2["placements"] and len(p1["graph_digest"]) == 64
    assert p1["spec_digest"] == _spec_digest(spec)
    pl = {p["id"]: p for p in p1["placements"]}
    assert set(pl) == {"pl_r_long_1", "pl_r_card_1", "pl_r_qa_1", "pl_r_num_1", "pl_r_qty_1"}
    assert pl["pl_r_long_1"]["path"] == "body.paragraph[1]" and pl["pl_r_long_1"]["rendered"] == STMT
    assert pl["pl_r_card_1"]["path"] == "cards[1].line" and pl["pl_r_card_1"]["rendered"] == f"成本结论：{STMT}"
    assert pl["pl_r_card_1"]["template"] == "{title}：{statement}" and pl["pl_r_card_1"]["rule_id"] == "r_card"
    assert pl["pl_r_qa_1"]["path"] == "qa[1].answer"
    # 与 r_card 共用 (cards, cards, cards[{index}].line) 计数 → cards[2]
    assert pl["pl_r_num_1"]["path"] == "cards[2].line" and pl["pl_r_num_1"]["rendered"] == "140"
    assert pl["pl_r_qty_1"]["path"] == "body.paragraph[2]" and pl["pl_r_qty_1"]["rendered"] == "140.0 kg（kg）"
    assert set(p1["delivery_form_ids"]) == {"longform", "cards", "qa"}
    assert p1["rendered"] and len(p1["rendered"]) == 5 and p1["rendered_count"] == 5
    for p in p1["placements"]:
        assert p["source_digest"] and len(p["render_digest"]) == 64 and p["tweak"] is None and p["tweak_digest"] is None
        _jsonschema("nf-projection-graph", {"schema": "nf-projection-graph/1", "id": p1["graph_id"], "title": p1["title"],
                    "delivery_form_ids": p1["delivery_form_ids"], "sources": p1["sources"], "placements": p1["placements"],
                    "created_at": AT, "updated_at": AT, "projection_spec": {"id": spec["id"], "version": spec["version"], "spec_digest": p1["spec_digest"]},
                    "projection_digest": p1["graph_digest"]})
    # point_unit 全字段 + computed_number/quantity 全字段模板
    full_point = copy.deepcopy(spec); full_point["rules"] = [
        {"id": "r_pt_all", "source_kind": "point_unit", "form_id": "longform", "unit_id": "body", "path": "body.pt[{index}].x",
         "template": "{id}|{title}|{label}|{statement}|v{version}", "order": "source_order"}]
    fp = _preview(core, ctx, full_point)
    assert fp["valid"] and fp["placements"][0]["rendered"] == f"{ctx['pt_id']}|成本结论|成本|{STMT}|v1", fp["placements"][0]
    full_num = copy.deepcopy(spec); full_num["rules"] = [
        {"id": "r_num_all", "source_kind": "computed_number", "form_id": "cards", "unit_id": "cards", "path": "cards[{index}].n",
         "template": "{id}|{value}|{display}|{unit}", "order": "source_order"}]
    fn = _preview(core, ctx, full_num)
    assert fn["valid"] and fn["placements"][0]["rendered"] == f"{ctx['num']}|140|140|", fn["placements"][0]
    full_qty = copy.deepcopy(spec); full_qty["rules"] = [
        {"id": "r_qty_all", "source_kind": "quantity", "form_id": "cards", "unit_id": "cards", "path": "cards[{index}].q",
         "template": "{value}|{display}|{unit}|{locale}", "order": "source_order"}]
    fq = _preview(core, ctx, full_qty)
    assert fq["valid"] and fq["placements"][0]["rendered"] == "140|140.0 kg|kg|en-US", fq["placements"][0]
    # 只有 point 来源时：其它 kind 规则未命中的 warnings 不阻断；全不命中 → NF-PSPEC-014 invalid
    only_pt = [ctx["sources"][0]]
    pw = _preview(core, ctx, spec, only_pt)
    assert pw["valid"] is True and len(pw["placements"]) == 3 and len(pw["warnings"]) == 2
    pt_only_spec = copy.deepcopy(spec); pt_only_spec["rules"] = [spec["rules"][3]]
    none = _preview(core, ctx, pt_only_spec, only_pt)
    assert none["valid"] is False and _has_issue(none, "NF-PSPEC-014", "$.rules")
    # 坏/缺 sources → issues（不抛异常，valid=false）
    miss = _ok(core, "projection-spec-preview", {"root": str(root), "spec": spec})
    assert miss["valid"] is False and _has_issue(miss, "NF-PSPEC-002", "$.sources")
    unk = _preview(core, ctx, spec, [{"id": "x", "kind": "markdown", "ref": "abc"}])
    assert unk["valid"] is False and _has_issue(unk, "NF-PSPEC-013", "$.sources[0].kind")
    ghost = _preview(core, ctx, spec, [{"id": "x", "kind": "point_unit", "ref": "pt_0000000000000000"}])
    assert ghost["valid"] is False and _has_issue(ghost, "NF-PSPEC-013", "$.sources[0].ref")
    assert _tree(root) == before, "preview 全程（含错误路径）零写盘"


# ------------------------------------------------------------------ Q5 apply = preview, idempotent, consent, old graph not rewritten

def test_q5_apply_matches_preview_idempotent_consent_and_old_graph_kept(core, tmp_path):
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    spec = _fixture("spec_core_three")
    spec["spec_digest"] = _spec_digest(spec)
    pre = _preview(core, ctx, spec)
    assert pre["valid"] is True
    # missing confirm → NF-PSPEC-011 zero write
    before = _tree(root)
    _err(core, "projection-spec-apply", {"root": str(root), "spec": spec, "sources": ctx["sources"], "at": AT}, "NF-PSPEC-011")
    assert _tree(root) == before
    ap = _apply(core, ctx, spec, at=AT, by="tester")
    assert ap["schema"] == "nf-projection-spec-apply/1" and ap["action"] == "apply" and ap["ok"] is True
    assert ap["already"] is False and ap["spec_digest"] == pre["spec_digest"]
    assert ap["projection_digest"] == pre["graph_digest"] == ap["graph_digest"]
    assert ap["preview_digest"] == pre["preview_digest"] and ap["graph_id"] == pre["graph_id"]
    assert ap["graph"]["placements"] == pre["placements"]
    assert ap["graph"]["projection_spec"] == {"id": spec["id"], "version": spec["version"], "spec_digest": pre["spec_digest"]}
    _jsonschema("nf-projection-graph", ap["graph"])
    gpath = root / "projections" / f"{ap['graph_id']}.json"
    assert gpath.is_file() and ap["path"] == f"projections/{ap['graph_id']}.json"
    assert ap["operation"]["schema"] == "nf-projection-operation/1" and ap["operation"]["action"] == "create"
    # show fresh (模板渲染被 V6-30 evaluate 认账: 不是 invalid)
    sh = _ok(core, "projection-show", {"root": str(root), "id": ap["graph_id"]})
    assert sh["state"] == "fresh" and sh["fresh"] == 5 and sh["affected"] == 0 and sh["issues"] == []
    assert sh["placements"][1]["template"] == "{title}：{statement}"
    imp = _ok(core, "projection-impact", {"root": str(root), "id": ap["graph_id"]})
    assert imp["complete"] is True and imp["summary"]["affected"] == 0 and imp["summary"]["fresh"] == 5
    # preview via source_graph → 同一 graph_digest
    pg = _ok(core, "projection-spec-preview", {"root": str(root), "spec": spec, "source_graph": ap["graph_id"]})
    assert pg["valid"] is True and pg["graph_digest"] == pre["graph_digest"] and pg["placements"] == pre["placements"]
    # 幂等：同 spec 再 apply → already=true，不重写（mtime/bytes 不变）
    bytes_before = gpath.read_bytes()
    stat_before = gpath.stat().st_mtime_ns
    again = _apply(core, ctx, spec, at=AT2, by="other")
    assert again["already"] is True and again["projection_digest"] == ap["projection_digest"]
    assert gpath.read_bytes() == bytes_before and gpath.stat().st_mtime_ns == stat_before
    # 显式同 graph_id 但 spec 变了 → NF-PSPEC-018，旧图不被改写
    changed = copy.deepcopy(spec); changed["rules"][0]["template"] = "【{title}】{statement}"; changed.pop("spec_digest", None)
    _err(core, "projection-spec-apply", {"root": str(root), "spec": changed, "sources": ctx["sources"], "confirm": True,
                                         "graph_id": ap["graph_id"], "at": AT3, "by": "tester"}, "NF-PSPEC-018")
    assert gpath.read_bytes() == bytes_before


# ------------------------------------------------------------------ Q6 only changing declaration switches projection

def test_q6_only_change_spec_switches_projection(core, tmp_path):
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    base = _fixture("spec_core_three")
    ap0 = _apply(core, ctx, base)
    g0 = root / "projections" / f"{ap0['graph_id']}.json"
    g0_bytes = g0.read_bytes()
    pre0 = _preview(core, ctx, base)
    assert pre0["valid"] is True

    # 1) template 变更（r_long）
    t1 = copy.deepcopy(base); t1["rules"][0]["template"] = "【{title}】{statement}"
    p1 = _preview(core, ctx, t1)
    assert p1["valid"] and p1["spec_digest"] != pre0["spec_digest"] and p1["graph_digest"] != pre0["graph_digest"]
    assert p1["graph_id"] != ap0["graph_id"]
    r_long = [p for p in p1["placements"] if p["id"] == "pl_r_long_1"][0]
    assert r_long["rendered"] == f"【成本结论】{STMT}"
    a1 = _apply(core, ctx, t1)
    assert a1["projection_digest"] == p1["graph_digest"] and a1["graph"]["placements"] == p1["placements"]
    assert a1["graph"]["id"] != ap0["graph"]["id"] and g0.read_bytes() == g0_bytes

    # 2) path 变更
    t2 = copy.deepcopy(base); t2["rules"][0]["path"] = "body.block[{index}].text"
    p2 = _preview(core, ctx, t2)
    assert p2["valid"] and p2["graph_digest"] != pre0["graph_digest"] and p2["graph_id"] != ap0["graph_id"]
    assert [p for p in p2["placements"] if p["id"] == "pl_r_long_1"][0]["path"] == "body.block[1].text"
    a2 = _apply(core, ctx, t2)
    assert a2["graph"]["placements"] == p2["placements"] and g0.read_bytes() == g0_bytes

    # 3) unit 变更（longform body → lead）
    t3 = copy.deepcopy(base); t3["rules"][0]["unit_id"] = "lead"
    p3 = _preview(core, ctx, t3)
    assert p3["valid"] and p3["graph_digest"] != pre0["graph_digest"]
    assert [p for p in p3["placements"] if p["id"] == "pl_r_long_1"][0]["unit_id"] == "lead"
    a3 = _apply(core, ctx, t3)
    assert a3["graph"]["placements"] == p3["placements"] and g0.read_bytes() == g0_bytes

    # 4) limit 变更（r_qa limit=1 无影响；新增 r_long limit=1 只留首点）+ 多 point 来源
    ctx2root = tmp_path / "root2"; ctx2root.mkdir()
    pa = _mk_point(core, ctx2root, STMT, "要点甲", labels=["甲"])
    pb = _mk_point(core, ctx2root, STMT2, "要点乙", labels=["乙"])
    ctx2 = {"root": ctx2root, "sources": [
        {"id": "src_a", "kind": "point_unit", "ref": pa["id"]},
        {"id": "src_b", "kind": "point_unit", "ref": pb["id"]}]}
    l0 = _preview(core, ctx2, base)
    assert l0["valid"] and len([p for p in l0["placements"] if p["rule_id"] == "r_long"]) == 2
    l1s = copy.deepcopy(base); l1s["rules"][0]["limit"] = 1
    p_l1 = _preview(core, ctx2, l1s)
    assert p_l1["valid"] and p_l1["spec_digest"] != l0["spec_digest"] and p_l1["graph_digest"] != l0["graph_digest"]
    assert len([p for p in p_l1["placements"] if p["rule_id"] == "r_long"]) == 1
    assert [p for p in p_l1["placements"] if p["id"] == "pl_r_long_1"][0]["source_id"] == "src_a"
    a_l1 = _apply(core, ctx2, l1s)
    assert a_l1["graph"]["placements"] == p_l1["placements"]
    # 5) order / limit 变更：declared 按 sources[].order 排序 vs source_order；limit=2
    compact = _fixture("spec_longform_compact")
    unordered = [dict(ctx2["sources"][0]), dict(ctx2["sources"][1])]
    o_source = _preview(core, ctx2, compact, unordered)
    assert o_source["valid"] and o_source["placements"][0]["source_id"] == "src_a" and len(o_source["placements"]) == 2
    ordered = [dict(ctx2["sources"][0], order=2), dict(ctx2["sources"][1], order=1)]
    o_declared = _preview(core, ctx2, compact, ordered)
    assert o_declared["valid"] and [p["source_id"] for p in o_declared["placements"]] == ["src_b", "src_a"]
    assert o_declared["placements"][0]["rendered"].startswith("【要点乙】")
    assert o_declared["graph_digest"] != o_source["graph_digest"]
    a_decl = _apply(core, ctx2, compact, ordered)
    assert [p["source_id"] for p in a_decl["graph"]["placements"]] == ["src_b", "src_a"]
    # limit=1 裁掉第二点
    lim = copy.deepcopy(compact); lim["rules"][0]["limit"] = 1
    o_lim = _preview(core, ctx2, lim, ordered)
    assert o_lim["valid"] and len(o_lim["placements"]) == 1 and o_lim["graph_digest"] != o_declared["graph_digest"]
    # 旧 base graph 仍可读且 fresh，未被以上任何 apply 改写
    sh0 = _ok(core, "projection-show", {"root": str(root), "id": ap0["graph_id"]})
    assert sh0["state"] == "fresh" and g0.read_bytes() == g0_bytes
    # 以上 apply 各自派生新 graph 文件（旧文件保留）
    ids = {p.stem for p in (root / "projections").glob("*.json")}
    assert {ap0["graph_id"], a1["graph_id"], a2["graph_id"], a3["graph_id"]} <= ids


# ------------------------------------------------------------------ Q7 tweak/reset keep template rendering

def test_q7_tweak_reset_on_template_graph(core, tmp_path):
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    base = _fixture("spec_core_three")
    ap = _apply(core, ctx, base)
    gid = ap["graph_id"]
    tw = _ok(core, "projection-tweak", {"root": str(root), "id": gid, "placement_id": "pl_r_card_1",
                                        "tweak": {"prefix": "★ "}, "confirm": True, "at": AT2, "by": "tester"})
    pl = [p for p in tw["graph"]["placements"] if p["id"] == "pl_r_card_1"][0]
    assert pl["rendered"] == f"★ 成本结论：{STMT}" and pl["template"] == "{title}：{statement}"
    sh = _ok(core, "projection-show", {"root": str(root), "id": gid})
    assert sh["state"] == "fresh" and sh["issues"] == []
    rs = _ok(core, "projection-reset", {"root": str(root), "id": gid, "placement_id": "pl_r_card_1", "confirm": True, "at": AT3, "by": "tester"})
    pl2 = [p for p in rs["graph"]["placements"] if p["id"] == "pl_r_card_1"][0]
    assert pl2["rendered"] == f"成本结论：{STMT}" and pl2["tweak"] is None and pl2["template"] == "{title}：{statement}"
    assert pl2["source_id"] == pl["source_id"] and pl2["source_digest"] == pl["source_digest"]
    assert _ok(core, "projection-show", {"root": str(root), "id": gid})["state"] == "fresh"


# ------------------------------------------------------------------ Q8 custom domain form target (no hardcoded forms)

def test_q8_custom_domain_form_target_without_core_change(core, tmp_path):
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    form_id = "case_brief"
    _write(root / "domain_packs" / "installed" / "case_pack" / "forms" / f"{form_id}.json", _form_doc(form_id))
    reg = _ok(core, "form-list", {"root": str(root)})
    assert any(f["id"] == form_id for f in reg["forms"]), "域包新 form 必须进入 V6-29 registry"
    spec = {
        "schema": "nf-projection-spec/1", "id": "spec_case_brief", "title": "案例简报投影", "version": "1.0.0",
        "rules": [
            {"id": "r_case", "source_kind": "point_unit", "form_id": form_id, "unit_id": "summary",
             "path": "summary.case[{index}]", "template": "{title}｜{statement}", "order": "source_order"}]}
    v = _ok(core, "projection-spec-validate", {"root": str(root), "spec": spec})
    assert v["valid"] is True, v["issues"]
    pre = _preview(core, ctx, spec)
    assert pre["valid"] is True and pre["delivery_form_ids"] == [form_id]
    assert pre["placements"][0]["form"] == form_id and pre["placements"][0]["unit_id"] == "summary"
    assert pre["placements"][0]["path"] == "summary.case[1]" and pre["placements"][0]["rendered"] == f"成本结论｜{STMT}"
    ap = _apply(core, ctx, spec)
    assert ap["projection_digest"] == pre["graph_digest"] and ap["graph"]["delivery_form_ids"] == [form_id]
    assert ap["graph"]["placements"] == pre["placements"]
    sh = _ok(core, "projection-show", {"root": str(root), "id": ap["graph_id"]})
    assert sh["state"] == "fresh" and sh["issues"] == []
    # 未注册 form 仍被拒（不是硬编码放行）
    bad = copy.deepcopy(spec); bad["id"] = "spec_bad_form"; bad["rules"][0]["form_id"] = "not_registered"
    bv = _ok(core, "projection-spec-validate", {"root": str(root), "spec": bad})
    assert bv["valid"] is False and _has_issue(bv, "NF-PSPEC-004", "$.rules[0].form_id")


# ------------------------------------------------------------------ Q9 source change → preview revalidates digest; impact/reproject still work

def test_q9_source_change_preview_new_digest_and_impact_reproject_template(core, tmp_path):
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    spec = _fixture("spec_core_three")
    pre0 = _preview(core, ctx, spec)
    ap = _apply(core, ctx, spec)
    gid = ap["graph_id"]
    assert _ok(core, "projection-impact", {"root": str(root), "id": gid})["summary"]["affected"] == 0
    # 编辑 point 来源
    sh = _ok(core, "projection-show", {"root": str(root), "id": gid})
    cur = [s for s in sh["sources"] if s["id"] == "src_cost"][0]["current_digest"]
    _ok(core, "point-edit", {"root": str(root), "id": ctx["pt_id"], "if_match_digest": cur, "statement": STMT2,
                             "confirm": True, "at": AT2, "by": "tester"})
    # preview 同 spec+sources → 新 source_digest / rendered / graph_digest；validate 仍合法
    pre1 = _preview(core, ctx, spec)
    assert pre1["valid"] is True and pre1["spec_digest"] == pre0["spec_digest"]
    assert pre1["graph_digest"] != pre0["graph_digest"] and pre1["graph_id"] != ap["graph_id"]
    pl_new = {p["id"]: p for p in pre1["placements"]}
    assert pl_new["pl_r_long_1"]["rendered"] == STMT2
    assert pl_new["pl_r_card_1"]["rendered"] == f"成本结论：{STMT2}"
    assert pl_new["pl_r_long_1"]["source_digest"] != pre0["placements"][0]["source_digest"]
    assert _ok(core, "projection-spec-validate", {"root": str(root), "spec": spec})["valid"] is True
    # 旧 graph 的 impact 标 affected 3（point→3 rules）；新鲜 2（computed_number / quantity）
    imp = _ok(core, "projection-impact", {"root": str(root), "id": gid})
    assert imp["complete"] is True and imp["issues"] == []
    assert imp["summary"]["affected"] == 3 and imp["summary"]["fresh"] == 2 and imp["summary"]["total"] == 5
    exp = {a["placement_id"]: a["expected_rendered"] for a in imp["affected"]}
    assert exp["pl_r_long_1"] == STMT2 and exp["pl_r_card_1"] == f"成本结论：{STMT2}"
    old_digest = ap["projection_digest"]
    rp = _ok(core, "projection-reproject", {"root": str(root), "id": gid, "confirm": True, "at": AT3, "by": "tester"})
    assert len(rp["changed"]) == 3 and rp["untouched"] == 2 and rp["projection_digest"] != old_digest
    gpl = {p["id"]: p for p in rp["graph"]["placements"]}
    assert gpl["pl_r_long_1"]["rendered"] == STMT2 and gpl["pl_r_card_1"]["rendered"] == f"成本结论：{STMT2}"
    assert gpl["pl_r_long_1"]["template"] == "{statement}" and gpl["pl_r_card_1"]["template"] == "{title}：{statement}"
    assert gpl["pl_r_long_1"]["source_digest"] == pl_new["pl_r_long_1"]["source_digest"]
    assert gpl["pl_r_num_1"]["rendered"] == "140"  # 不受 point 编辑影响
    imp2 = _ok(core, "projection-impact", {"root": str(root), "id": gid})
    assert imp2["complete"] is True and imp2["summary"]["affected"] == 0 and imp2["summary"]["fresh"] == 5
    assert _ok(core, "projection-show", {"root": str(root), "id": gid})["state"] == "fresh"
    # 旧版本图仍可按 digest 读取（历史快照）
    hist = _ok(core, "projection-show", {"root": str(root), "id": gid, "digest": old_digest})
    assert hist["historical"] is True and hist["projection_digest"] == old_digest
    # 基于 source_graph 的来源也可重新预览新版（apply 了新 spec 的新图）
    pre_graph = _ok(core, "projection-spec-preview", {"root": str(root), "spec": spec, "source_graph": gid})
    assert pre_graph["valid"] is True and pre_graph["placements"] == rp["graph"]["placements"]
    assert pre_graph["placements"][0]["rendered"] == STMT2 and pre_graph["spec_digest"] == pre0["spec_digest"]


# ------------------------------------------------------------------ Q10 stored specs/list/show and malformed requests

def test_q10_stored_specs_registry_and_malformed_requests(core, tmp_path):
    root = tmp_path / "root"; root.mkdir()
    # 没有存储目录时 list 只有 builtin
    l0 = _ok(core, "projection-spec-list", {"root": str(root)})
    assert l0["count"] == 2 and l0["invalid_count"] == 0
    # 合法自定义存储声明
    custom = _fixture("spec_longform_compact"); custom["id"] = "spec_my_custom"; custom["title"] = "我的声明"
    _write(root / "projection-specs" / "spec_my_custom.json", custom)
    # 坏 JSON / id 不一致 / 与 builtin 冲突 → explicit invalid，不静默跳过
    (root / "projection-specs" / "spec_broken.json").write_text("{not json", encoding="utf-8")
    mismatch = copy.deepcopy(custom); mismatch["id"] = "spec_other_name"
    _write(root / "projection-specs" / "spec_mismatch.json", mismatch)
    _write(root / "projection-specs" / "spec_core_three.json", copy.deepcopy(custom) | {"id": "spec_core_three"})
    l1 = _ok(core, "projection-spec-list", {"root": str(root)})
    ids = {s["id"] for s in l1["specs"]}
    assert "spec_my_custom" in ids and l1["count"] == 3
    inv_codes = {iv["code"] for iv in l1["invalid"]}
    assert inv_codes == {"NF-PSPEC-019"} and l1["invalid_count"] == 3, l1["invalid"]
    assert any(iv["id"] == "spec_core_three" and "冲突" in iv["message"] for iv in l1["invalid"])
    sh = _ok(core, "projection-spec-show", {"root": str(root), "id": "spec_my_custom"})
    assert sh["found"] is True and sh["source"] == {"kind": "project", "path": "projection-specs/spec_my_custom.json"}
    assert sh["valid"] is True and sh["spec_digest"] == _spec_digest(custom)
    _err(core, "projection-spec-show", {"root": str(root), "id": "spec_core_three_missing"}, "NF-PSPEC-020")
    _err(core, "projection-spec-show", {"root": str(root), "id": "spec_broken"}, "NF-PSPEC-019")
    _err(core, "projection-spec-show", {"root": str(root), "id": "../evil"}, "NF-PSPEC-002")
    # malformed requests
    _err(core, "projection-spec-validate", {}, "NF-PSPEC-002")
    _err(core, "projection-spec-validate", {"spec": "not-object"}, "NF-PSPEC-002")
    _ok(core, "projection-spec-preview", {"root": str(root), "spec": _fixture("spec_core_three")})  # valid=false, issues；只读诊断仍 exit 0
    spec = _fixture("spec_core_three")
    m = _ok(core, "projection-spec-preview", {"root": str(root), "spec": spec})
    assert m["valid"] is False and _has_issue(m, "NF-PSPEC-002", "$.sources")
    no_valid_form = copy.deepcopy(spec); no_valid_form["rules"][0]["source_kind"] = "nope"
    v = _ok(core, "projection-spec-validate", {"root": str(root), "spec": no_valid_form})
    assert v["valid"] is False and _has_issue(v, "NF-PSPEC-001", "$.rules[0].source_kind")
    # apply 无 root → 002
    _err(core, "projection-spec-apply", {"spec": spec, "confirm": True}, "NF-PSPEC-002")


# ------------------------------------------------------------------ Q11 deterministic digest + title/id override

def test_q11_digest_determinism_and_graph_id_derivation(core, tmp_path):
    ctx = _setup(core, tmp_path / "root")
    spec = _fixture("spec_core_three")
    p1 = _preview(core, ctx, spec)
    # 相同输入不同 title 参数 → graph_id/graph_digest 不同（title 参与派生与 digest）
    p2 = _preview(core, ctx, spec, title="另一个标题")
    assert p2["valid"] and p2["graph_id"] != p1["graph_id"] and p2["graph_digest"] != p1["graph_digest"]
    # 显式 graph_id：preview 与 apply 同
    explicit = "proj_v635explicit01"
    p3 = _preview(core, ctx, spec, graph_id=explicit)
    assert p3["valid"] and p3["graph_id"] == explicit and p3["graph_digest"] != p1["graph_digest"]
    a3 = _apply(core, ctx, spec, graph_id=explicit)
    assert a3["graph_id"] == explicit and a3["projection_digest"] == p3["graph_digest"]
    # 非法 graph_id / title
    bad_id = _preview(core, ctx, spec, graph_id="BAD ID")
    assert bad_id["valid"] is False and _has_issue(bad_id, "NF-PSPEC-002", "$.graph_id")
    bad_title = _preview(core, ctx, spec, title="x" * 201)
    assert bad_title["valid"] is False and _has_issue(bad_title, "NF-PSPEC-002", "$.title")
    # sources 自动 id（缺 id）确定性
    noid = [{"kind": "point_unit", "ref": ctx["pt_id"]}, {"kind": "computed_number", "ref": ctx["num"]},
            {"kind": "quantity", "ref": ctx["num_q"]}]
    q1 = _preview(core, ctx, spec, noid)
    q2 = _preview(core, ctx, spec, noid)
    assert q1["valid"] and q1["graph_digest"] == q2["graph_digest"]
    assert [s["id"] for s in q1["sources"]] == ["src_point_unit_1", "src_computed_number_1", "src_quantity_1"]
    # duplicate source id → issue
    dup = [{"id": "dupe", "kind": "point_unit", "ref": ctx["pt_id"]}, {"id": "dupe", "kind": "point_unit", "ref": ctx["pt_id"]}]
    d = _preview(core, ctx, spec, dup)
    assert d["valid"] is False and _has_issue(d, "NF-PSPEC-002", "$.sources[1].id")


# ------------------------------------------------------------------ Q12 index_base / path grammars

def test_q12_index_base_and_path_patterns(core, tmp_path):
    ctx = _setup(core, tmp_path / "root")
    spec = _fixture("spec_core_three")
    z = copy.deepcopy(spec); z["index_base"] = 0
    pz = _preview(core, ctx, z)
    assert pz["valid"] and pz["spec_digest"] != _spec_digest(spec)
    paths = {p["id"]: p["path"] for p in pz["placements"]}
    assert paths["pl_r_long_1"] == "body.paragraph[0]" and paths["pl_r_card_1"] == "cards[0].line"
    assert paths["pl_r_num_1"] == "cards[1].line" and paths["pl_r_qa_1"] == "qa[0].answer"
    assert _apply(core, ctx, z)["graph"]["placements"] == pz["placements"]
    # 不同单位/不同 path 模式各自独立计数；同一 (form,unit,pattern) 共享
    multi = {"schema": "nf-projection-spec/1", "id": "spec_multi_paths", "version": "1.0.0", "rules": [
        {"id": "a", "source_kind": "point_unit", "form_id": "longform", "unit_id": "body", "path": "body.p[{index}]", "template": "{statement}"},
        {"id": "b", "source_kind": "computed_number", "form_id": "longform", "unit_id": "body", "path": "body.p[{index}]", "template": "{display}"},
        {"id": "c", "source_kind": "quantity", "form_id": "longform", "unit_id": "body", "path": "body.q[{index}]", "template": "{display}"}]}
    pm = _preview(core, ctx, multi)
    assert pm["valid"]
    by_rule = {p["rule_id"]: p["path"] for p in pm["placements"]}
    # a 与 b 共享 (longform,body,body.p[{index}]) → [1],[2]；c 独立 → [1]
    assert by_rule == {"a": "body.p[1]", "b": "body.p[2]", "c": "body.q[1]"}, by_rule
    # 同 source_kind 对同 form/unit/path 重复声明 → NF-PSPEC-010
    dup = copy.deepcopy(multi); dup["rules"].append(copy.deepcopy(multi["rules"][0]) | {"id": "a2"})
    dv = _ok(core, "projection-spec-validate", {"root": str(ctx["root"]), "spec": dup})
    assert dv["valid"] is False and _has_issue(dv, "NF-PSPEC-010", "$.rules[3].path")


# ------------------------------------------------------------------ Q13 three surfaces / registry / consent / digests

def test_q13_registry_manifests_cli_consent_and_mcp_snapshot(core, tmp_path):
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
        assert e["input_schema"].get("additionalProperties") is False and e["input_schema"]["required"]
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
    # CLI 与 core 同 digest
    lc = _cli_ok("projection-spec", "list", "--root", str(tmp_path / "nocore"))
    assert lc["schema"] == "nf-projection-spec-list/1" and lc["count"] == _ok(core, "projection-spec-list", {"root": str(tmp_path / "nocore")})["count"]
    spec = _fixture("spec_core_three")
    vc = _cli_ok("projection-spec", "validate", str(SPECS_DIR / "spec_core_three.json"))
    assert vc["valid"] is True and vc["spec_digest"] == _ok(core, "projection-spec-validate", {"spec": spec})["spec_digest"]
    ctx = _setup(core, tmp_path / "root")
    root = ctx["root"]
    src_file = _write(tmp_path / "sources.json", ctx["sources"])
    spec_file = _write(tmp_path / "spec_core_three.json", spec)
    pv_core = _ok(core, "projection-spec-preview", {"root": str(root), "spec": spec, "sources": ctx["sources"]})
    pv_cli = _cli_ok("projection-spec", "preview", str(spec_file), "--root", str(root), "--sources", str(src_file))
    assert pv_cli["graph_digest"] == pv_core["graph_digest"] and pv_cli["preview_digest"] == pv_core["preview_digest"]
    assert pv_cli["placements"] == pv_core["placements"]
    # CLI apply 无 --confirm → NF-PSPEC-011
    before = _tree(root)
    e = _cli_err("projection-spec", "apply", str(spec_file), "--root", str(root), "--sources", str(src_file))
    assert e["code"] == "NF-PSPEC-011" and _tree(root) == before
    ap_cli = _cli_ok("projection-spec", "apply", str(spec_file), "--root", str(root), "--sources", str(src_file),
                     "--confirm", "--at", AT, "--by", "tester")
    assert ap_cli["projection_digest"] == pv_core["graph_digest"] and ap_cli["graph_digest"] == pv_core["graph_digest"]
    # CLI show/list 看到新图；profile 同 digest
    sh_cli = _cli_ok("projection", "show", ap_cli["graph_id"], "--root", str(root))
    assert sh_cli["projection_digest"] == ap_cli["projection_digest"] and sh_cli["state"] == "fresh"
    sh_spec = _cli_ok("projection-spec", "show", "--id", "spec_core_three")
    assert sh_spec["valid"] is True and sh_spec["spec_digest"] == pv_core["spec_digest"]
    # 错误 envelopes 带 path/fix（CLI 与 core 同错码）
    err = _cli_ok("projection-spec", "validate", str(_write(tmp_path / "bad_spec.json", {**spec, "rules": [{**spec["rules"][0], "form_id": "nope"}]})))
    assert err["valid"] is False and "NF-PSPEC-004" in {i["code"] for i in err["issues"]} and all(i.get("fix") and i.get("path") for i in err["issues"])


# ------------------------------------------------------------------ Q14 Studio static surface (honest partial)

def test_q14_studio_static_surface():
    src = REPO / "app" / "windows" / "src"
    files = [src / "NFStudio.App" / "Pages" / "ProjectionSpecPage.xaml",
             src / "NFStudio.App" / "Pages" / "ProjectionSpecPage.xaml.cs",
             src / "NFStudio.App.Core" / "ProjectionSpecService.cs",
             src / "NFStudio.App" / "AppServices.cs",
             src / "NFStudio.App" / "MainWindow.xaml",
             src / "NFStudio.App" / "MainWindow.xaml.cs"]
    for p in files:
        assert p.is_file(), f"Studio 静态面缺 {p}"
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in files)
    for needle in ("projection-spec-list", "projection-spec-show", "projection-spec-validate", "projection-spec-preview",
                   "projection-spec-apply", "ProjectionSpecService", "ProjectionSpecPage", "OnProjectionSpec",
                   "AccessKey", "AutomationProperties", "LiveSetting", "NF-PSPEC", "template",
                   "ConfirmCheck", "SpecEditor", "SourcesEditor"):
        assert needle in text, f"Studio 静态面缺 {needle}"
    xaml = (src / "NFStudio.App" / "Pages" / "ProjectionSpecPage.xaml").read_text(encoding="utf-8")
    assert "AutomationProperties.Name" in xaml and "AccessKey" in xaml and "ListView" in xaml
    for b in ("ValidateButton", "PreviewButton", "ApplyButton", "ConfirmCheck", "SpecEditor", "SourcesEditor"):
        assert b in xaml


# ------------------------------------------------------------------ S5 performance / bad inputs

def test_s5_performance_list_and_preview_apply(core, tmp_path):
    root = tmp_path / "root"
    sdir = root / "projection-specs"
    sdir.mkdir(parents=True)
    base = _fixture("spec_longform_compact")
    for i in range(100):
        s = copy.deepcopy(base); s["id"] = f"spec_perf_{i:03d}"; s["title"] = f"perf {i}"
        _write(sdir / f"spec_perf_{i:03d}.json", s)
    l0 = _ok(core, "projection-spec-list", {"root": str(root)})
    assert l0["count"] == 102 and l0["invalid_count"] == 0

    def _list_round():
        inner = []
        for _ in range(20):
            t0 = time.perf_counter(); _ok(core, "projection-spec-list", {"root": str(root)}); inner.append((time.perf_counter() - t0) * 1000)
        return inner

    listing = perf_gate.measure(_list_round, [
        {"id": "v6_35.spec_list.p95", "budget_ms": 150.0, "metric": "p95"},
    ])[0]
    # 40 rules from 1 point source → 40 placements; preview p95 + real apply equals preview
    ctx = _setup(core, tmp_path / "perfroot")
    rules = [{"id": f"r_{i:02d}", "source_kind": "point_unit", "form_id": "longform", "unit_id": "body",
              "path": f"body.s{i:02d}[{{index}}].text", "template": "{title}·{statement}·#{i}"} for i in range(40)]
    # fix: {i} isn't a placeholder — use plain literal #i outside braces
    rules = [{"id": f"r_{i:02d}", "source_kind": "point_unit", "form_id": "longform", "unit_id": "body",
              "path": f"body.s{i:02d}[{{index}}].text", "template": "【{title}】{statement} #" + str(i)} for i in range(40)]
    big = {"schema": "nf-projection-spec/1", "id": "spec_perf_40_rules", "version": "1.0.0", "rules": rules}
    v = _ok(core, "projection-spec-validate", {"root": str(ctx["root"]), "spec": big})
    assert v["valid"] is True and v["rules_count"] == 40
    pt_src = [ctx["sources"][0]]
    p_big = _preview(core, ctx, big, pt_src)
    assert p_big["valid"] is True and p_big["placement_count"] == 40

    def _preview_round():
        inner = []
        for _ in range(20):
            t0 = time.perf_counter(); _preview(core, ctx, big, pt_src); inner.append((time.perf_counter() - t0) * 1000)
        return inner

    preview = perf_gate.measure(_preview_round, [
        {"id": "v6_35.preview_40.p95", "budget_ms": 200.0, "metric": "p95"},
    ])[0]
    t0 = time.perf_counter()
    ap = _apply(core, ctx, big, pt_src)
    apply_ms = (time.perf_counter() - t0) * 1000
    assert ap["placement_count"] == 40 and ap["projection_digest"] == p_big["graph_digest"]
    assert ap["graph"]["placements"] == p_big["placements"]
    print(f"[perf v6-35] list102 p95={listing.measured_ms:.1f}ms preview40 p95={preview.measured_ms:.1f}ms apply40={apply_ms:.1f}ms")
    perf_gate.enforce([listing, preview])
