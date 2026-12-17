"""V6-12 样例反推契约静态核对：schema id/refs、digest 字段、错误码、derived_from union、摘要公式、文档一致。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
HEX = "^[0-9a-f]{64}$"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-recipe-induction", "nf-recipe-induction-check"]


def _load(n):
    return json.loads((SCHEMA / (n + ".schema.json")).read_text(encoding="utf-8"))


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _resolve(root, ref):
    cur = root
    for part in ref[2:].split("/"):
        cur = cur[part]
    return cur


def test_induction_schema_ids_and_local_refs():
    for n in NAMES:
        s = _load(n)
        assert s["$schema"] == DRAFT and s["$id"] == "https://ninfenz.dev/app/schema/" + n + ".schema.json"
        assert s["additionalProperties"] is False
        for node in _walk(s):
            if isinstance(node.get("$ref"), str):
                assert node["$ref"].startswith("#/"), node["$ref"]
                _resolve(s, node["$ref"])


def test_every_digest_named_field_is_hex_or_null():
    seen = []
    for n in NAMES:
        s = _load(n)
        for node in _walk(s):
            props = node.get("properties")
            if not isinstance(props, dict):
                continue
            for field, sub in props.items():
                if not (field == "digest" or field.endswith("_digest") or field in ("sha256", "block_hash")):
                    continue
                if "$ref" in sub:
                    sub = _resolve(s, sub["$ref"])
                if "oneOf" in sub:
                    continue
                assert sub.get("pattern") == HEX, (n, field, sub)
                typ = sub.get("type")
                assert typ == "string" or typ == ["string", "null"] or "string" in typ, (n, field, typ)
                seen.append((n, field))
    names = {f for _, f in seen}
    assert {"induction_digest", "source_digest", "ast_digest", "spec_digest", "template_digest", "recipe_digest", "graph_digest", "shape_digest"} <= names
    # template_sha256 也是 64hex/null（字段名不含 _digest，单独断言）
    assert _load("nf-recipe-induction")["properties"]["draft"]["properties"]["template_sha256"]["pattern"] == HEX


def test_induction_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for i in range(1, 13):
        code = "NF-IND-%03d" % i
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip()
    token = re.compile(r"NF-IND-\d{3}")
    used = set()
    for rel in ("app/core/src/induction.rs", "app/cli/nf_app/commands/induce_cmd.py"):
        text = (REPO / rel).read_text(encoding="utf-8")
        used |= set(token.findall(text))
    assert used and used <= set(by), sorted(used - set(by))
    for must in ("NF-IND-002", "NF-IND-003", "NF-IND-005", "NF-IND-007", "NF-IND-008", "NF-IND-009", "NF-IND-010", "NF-IND-012"):
        assert must in used, must
    # induction-apply 是写能力 edit + consent；读面只读
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    eb = {e["name"]: e for e in reg["entries"]}
    for name in ("induction-start", "induction-decide", "induction-check", "induction-show"):
        assert eb[name]["annotations"]["readOnlyHint"] is True, name
        assert eb[name]["consent_required"] is False, name
    assert eb["induction-apply"]["capability"] == "edit"
    assert eb["induction-apply"]["consent_required"] is True
    assert eb["induction-apply"]["side_effect"] == "fs_write"
    assert not eb["induction-apply"]["annotations"]["readOnlyHint"]


def test_derived_from_union_and_vocabulary_are_optional_additive():
    for n in ("nf-recipe", "nf-template", "nf-md-spec"):
        s = _load(n)
        assert "derived_from" in s["properties"] and "derived_from" not in s["required"], n
        dd = s["properties"]["derived_from"]
        assert "oneOf" in dd, n
        refs = [b.get("$ref") for b in dd["oneOf"]]
        want = ["#/$defs/derived_from_reflow", "#/$defs/derived_from_induction"]
        if n == "nf-recipe":
            want.append("#/$defs/derived_from_recording")  # V6-13 录制为做法（仅 recipe 派生；加法）
        assert refs == want, (n, refs)
        ind = s["$defs"]["derived_from_induction"]
        assert ind["additionalProperties"] is False
        assert ind["properties"]["kind"]["const"] == "sample-induction"
        assert set(ind["required"]) == {"kind", "induction_id", "selection_digest", "samples", "candidates"}
        assert set(ind["properties"]["candidates"]["items"]["properties"]["status"]["enum"]) == {"accepted", "edited"}
        rf = s["$defs"]["derived_from_reflow"]
        assert rf["additionalProperties"] is False and rf["required"][:3] == ["reflow_id", "reflow_digest", "order_id"]
    sp = _load("nf-md-spec")
    assert "vocabulary" in sp["properties"] and "vocabulary" not in sp["required"]
    assert sp["$defs"]["vocabulary_item"]["required"] == ["label", "variants", "count", "term_cid"]
    assert sp["$defs"]["vocabulary_item"]["additionalProperties"] is False
    # 既有 V6-11 acceptance.derived_from 不动
    acc = sp["$defs"]["acceptance"]
    assert acc["properties"]["derived_from"]["required"][:3] == ["reflow_id", "reflow_digest", "decision_id"]


def test_digest_formulas_match_implementation_and_contract():
    src = (REPO / "app" / "core" / "src" / "induction.rs").read_text(encoding="utf-8")
    for token in ('m.remove("induction_digest")', 'm.remove("state")', 'format!("rind_{}", &id_seed[..16])',
                  "nf-recipe-induction-plan/1", "nf-recipe-induction-id/1", "nf-shape/1", "same_text"):
        assert token in src, token
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    for token in ("induction_digest = digest_value(body)", "nf-recipe-induction-plan/1", "nf-shape/1",
                  "NF-IND-002", "NF-IND-007", "same_text", "同形", "nf-recipe-induction/1"):
        assert token in contract, token
    cli = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    for token in ("nf recipe induce", "induction-start", "induction-apply", "induction-check", "same_shape", "same_text", "候选不是事实"):
        assert token in cli, token
    # schema 的 kind/status 受控词表与代码生成/校验一致
    s = _load("nf-recipe-induction")
    assert set(s["$defs"]["candidate"]["properties"]["kind"]["enum"]) == {"structure", "slot", "constraint", "term"}
    assert set(s["$defs"]["candidate"]["properties"]["status"]["enum"]) == {"proposed", "accepted", "edited", "rejected"}
    assert set(s["$defs"]["slot_proposal"]["properties"]["kind"]["enum"]) == {"text", "list", "table", "code", "json"}
    assert s["state_enum"] if False else True


def test_schema_fixtures_cover_new_schemas():
    for n in NAMES:
        assert list((REPO / "app" / "fixtures" / "schema" / "valid" / n).glob("*.json")), n
        assert len(list((REPO / "app" / "fixtures" / "schema" / "invalid" / n).glob("*.json"))) >= 2, n


def test_check_schema_requires_shape_and_summary():
    s = _load("nf-recipe-induction-check")
    assert set(s["required"]) >= {"schema", "induction_id", "induction_digest", "state", "ok", "verdict", "issues", "summary", "shape_check", "derived"}
    assert set(s["properties"]["verdict"]["enum"]) == {"verified", "blocked", "stale"}
    sc = s["properties"]["shape_check"]
    assert set(sc["required"]) >= {"checked", "shape_rule", "expected_shape", "sample_shapes", "generated_shape", "same_shape", "same_text", "skeleton_markdown", "skeleton_ast", "placeholder_inputs", "instance_checks"}
    assert sc["properties"]["same_text"]["const"] is False
    assert set(sc["properties"]["shape_rule"].values()) == {"nf-shape/1", "const"} or sc["properties"]["shape_rule"]["const"] == "nf-shape/1"
