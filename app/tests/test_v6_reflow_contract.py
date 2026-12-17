"""V6-11 回槽契约静态核对：schema digest 字段/错误码/derived_from 可选/摘要公式与文档一致。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
HEX = "^[0-9a-f]{64}$"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-recipe-reflow", "nf-recipe-reflow-check"]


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


def test_reflow_schema_ids_and_local_refs():
    for n in NAMES:
        s = _load(n)
        assert s["$schema"] == DRAFT and s["$id"] == "https://ninfenz.dev/app/schema/" + n + ".schema.json"
        assert s["additionalProperties"] is False
        for node in _walk(s):
            if isinstance(node.get("$ref"), str):
                assert node["$ref"].startswith("#/")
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
                typ = sub.get("type")
                assert sub.get("pattern") == HEX, (n, field, sub)
                assert typ in ("string", ["string", "null"]) or "string" in typ, (n, field, typ)
                seen.append((n, field))
    names = {f for _, f in seen}
    assert {"reflow_digest", "artifact_digest", "provenance_digest", "expected_digest", "actual_digest", "sha256", "spec_digest"} <= names


def test_reflow_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for i in range(1, 13):
        code = "NF-RFL-%03d" % i
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip()
    token = re.compile(r"NF-RFL-\d{3}")
    used = set()
    for rel in ("app/core/src/reflow.rs", "app/cli/nf_app/commands/reflow_cmd.py"):
        text = (REPO / rel).read_text(encoding="utf-8")
        used |= set(token.findall(text))
    assert used and used <= set(by), sorted(used - set(by))
    assert "NF-RFL-002" in used and "NF-RFL-007" in used and "NF-RFL-008" in used and "NF-RFL-009" in used


def test_derived_from_is_optional_additive_on_existing_schemas():
    for n, required_has in (("nf-recipe", False), ("nf-asset", False), ("nf-template", False), ("nf-md-spec", False)):
        s = _load(n)
        if n == "nf-md-spec":
            acc = s["$defs"]["acceptance"]
            assert "derived_from" in acc["properties"]
            assert "derived_from" not in acc["required"]
            assert acc["properties"]["derived_from"]["required"][0:3] == ["reflow_id", "reflow_digest", "decision_id"]
            assert "derived_from" in s["properties"] and "derived_from" not in s["required"]
        else:
            assert "derived_from" in s["properties"], n
            assert "derived_from" not in s["required"], n
        if n == "nf-asset":
            continue
        # V6-12 是加法：derived_from 变成 oneOf（V6-11 reflow 分支 / V6-12 sample-induction 分支），两形态不变
        assert "oneOf" in s["properties"]["derived_from"], n
        refs = [b.get("$ref") for b in s["properties"]["derived_from"]["oneOf"]]
        want = ["#/$defs/derived_from_reflow", "#/$defs/derived_from_induction"]
        if n == "nf-recipe":
            want.append("#/$defs/derived_from_recording")  # V6-13 录制为做法（仅 recipe 派生）
            rec = s["$defs"]["derived_from_recording"]
            assert rec["additionalProperties"] is False
            assert rec["properties"]["kind"]["const"] == "recipe-recording"
        assert refs == want, (n, refs)
        rf = s["$defs"]["derived_from_reflow"]
        assert rf["required"][:3] == ["reflow_id", "reflow_digest", "order_id"], (n, rf["required"])
        assert rf["additionalProperties"] is False, n
        ind = s["$defs"]["derived_from_induction"]
        assert ind["required"][0] == "kind" and ind["properties"]["kind"]["const"] == "sample-induction"
        assert ind["additionalProperties"] is False


def test_digest_formula_matches_implementation_and_contract():
    src = (REPO / "app" / "core" / "src" / "reflow.rs").read_text(encoding="utf-8")
    assert 'm.remove("reflow_digest");' in src and 'm.remove("state");' in src
    assert 'format!("rfl_{}", &digest_value(&source)?[..16])' in src
    assert 'nf-recipe-reflow-plan/1' in src
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "reflow_digest = digest_value(body)" in contract
    assert "nf-recipe-reflow-plan/1" in contract
    assert "NF-RFL-002" in contract


def test_schema_fixtures_cover_new_schemas():
    for n in NAMES:
        assert list((REPO / "app" / "fixtures" / "schema" / "valid" / n).glob("*.json")), n
        assert len(list((REPO / "app" / "fixtures" / "schema" / "invalid" / n).glob("*.json"))) >= 2, n


def test_check_schema_requires_verdict_coverage_issues():
    s = _load("nf-recipe-reflow-check")
    assert set(s["required"]) >= {"schema", "reflow_id", "reflow_digest", "state", "ok", "verdict", "issues", "coverage", "replay", "derived"}
    assert set(s["properties"]["verdict"]["enum"]) == {"verified", "blocked", "stale"}
    cov = s["properties"]["coverage"]
    assert set(cov["required"]) == {"total_blocks", "covered", "missing", "duplicate", "overlap"}
