"""V6-13 录制为做法契约静态核对：schema id/本地 refs、digest 字段口径、错误码/registry 分类、derived_from union、白名单、文档一致。"""
from __future__ import annotations

import json
import re
from pathlib import Path

from conftest import REPO

SCHEMA = REPO / "app" / "schema"
HEX = "^[0-9a-f]{64}$"
DRAFT = "https://json-schema.org/draft/2020-12/schema"
NAMES = ["nf-recipe-recording", "nf-recipe-recording-replay", "nf-recipe-recording-check"]
ACTIONS = {"slot.set", "slot.edit", "param.set", "assemble", "export"}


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


def test_recording_schema_ids_and_local_refs():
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
                if not (field == "digest" or field.endswith("_digest") or field in ("sha256",)):
                    continue
                if "$ref" in sub:
                    sub = _resolve(s, sub["$ref"])
                if "oneOf" in sub:
                    continue
                assert sub.get("pattern") == HEX, (n, field, sub)
                seen.append((n, field))
    names = {f for _, f in seen}
    assert {"recording_digest", "base_state_digest", "entry_digest", "before_digest", "after_digest",
            "markdown_digest", "result_digest", "spec_digest", "plan_digest", "replay_digest",
            "base_digest", "expected_final_digest", "sha256"} <= names, sorted(names)


def test_recording_error_codes_registered_and_used():
    rows = json.loads((SCHEMA / "error_codes.json").read_text(encoding="utf-8"))["codes"]
    by = {r["code"]: r for r in rows}
    assert len(by) == len(rows)
    for i in range(1, 15):
        code = "NF-REC-%03d" % i
        assert code in by, code
        assert by[code]["severity"] in ("error", "warn") and isinstance(by[code]["exit"], int)
        assert by[code]["message"].strip() and by[code]["fix"].strip()
    token = re.compile(r"NF-REC-\d{3}")
    used = set()
    for rel in ("app/core/src/recording.rs", "app/cli/nf_app/commands/record_cmd.py"):
        used |= set(token.findall((REPO / rel).read_text(encoding="utf-8")))
    assert used and used <= set(by), sorted(used - set(by))
    for must in ("NF-REC-002", "NF-REC-005", "NF-REC-006", "NF-REC-007", "NF-REC-008", "NF-REC-009", "NF-REC-011", "NF-REC-012", "NF-REC-013"):
        assert must in used, must


def test_recording_registry_read_write_and_consent_classification():
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    eb = {e["name"]: e for e in reg["entries"]}
    for name in ("recording-show", "recording-check", "recording-replay"):
        assert eb[name]["annotations"]["readOnlyHint"] is True, name
        assert eb[name]["consent_required"] is False, name
        assert eb[name]["side_effect"] == "none", name
        assert eb[name]["capability"] is None, name
    for name in ("recording-start", "recording-step", "recording-stop", "recording-cancel",
                 "recording-decide", "recording-recompile", "recording-save"):
        assert eb[name]["capability"] == "edit", name
        assert eb[name]["consent_required"] is True, name
        assert eb[name]["side_effect"] == "fs_write", name
        assert eb[name]["annotations"]["readOnlyHint"] is False, name
    # 输入 schema 封闭 & 必填齐全
    assert set(eb["recording-start"]["input_schema"]["required"]) == {"at", "root"}
    assert eb["recording-step"]["input_schema"]["properties"]["action"]["enum"] == [
        "slot.set", "slot.edit", "param.set", "assemble", "export"]
    assert eb["recording-step"]["input_schema"]["additionalProperties"] is False
    assert set(eb["recording-save"]["input_schema"]["required"]) == {"confirm", "recording_id", "root"}
    # protocol/capabilities.json 授权桶
    caps = json.loads((REPO / "protocol" / "capabilities.json").read_text(encoding="utf-8"))["capabilities"]
    for name in ("recording-start", "recording-step", "recording-stop", "recording-cancel",
                 "recording-decide", "recording-recompile", "recording-save"):
        assert caps.get(name) == "edit", name
    for name in ("recording-show", "recording-check", "recording-replay"):
        assert name not in caps, name


def test_derived_from_recording_branch_additive_only_on_recipe():
    rec = _load("nf-recipe")
    dd = rec["properties"]["derived_from"]
    refs = [b.get("$ref") for b in dd["oneOf"]]
    assert refs == ["#/$defs/derived_from_reflow", "#/$defs/derived_from_induction", "#/$defs/derived_from_recording"]
    br = rec["$defs"]["derived_from_recording"]
    assert br["additionalProperties"] is False
    assert br["properties"]["kind"]["const"] == "recipe-recording"
    assert set(br["required"]) == {"kind", "recording_id", "recording_digest", "base_state_digest", "steps"}
    assert set(br["properties"]["steps"]["items"]["properties"]["status"]["enum"]) == {"kept", "edited"}
    assert set(br["properties"]["steps"]["items"]["properties"]["action"]["enum"]) == ACTIONS
    assert br["properties"]["recording_id"]["pattern"] == "^rec_[0-9a-f]{16}$"
    # reflow/induction 分支原样保留；template/md-spec 不加 recording 分支
    for n in ("nf-template", "nf-md-spec"):
        s = _load(n)
        assert [b.get("$ref") for b in s["properties"]["derived_from"]["oneOf"]] == [
            "#/$defs/derived_from_reflow", "#/$defs/derived_from_induction"], n
    # recipe-card 可选 derived_from 透传（参与 card_digest）
    card = _load("nf-recipe-card")
    assert "derived_from" in card["properties"] and "derived_from" not in card["required"]
    assert "derived_from" in (REPO / "app" / "core" / "src" / "recipe_card.rs").read_text(encoding="utf-8")


def test_recording_schemas_whitelist_state_machine_and_no_exec_channel():
    s = _load("nf-recipe-recording")
    assert set(s["properties"]["state"]["enum"]) == {
        "recording", "stopped", "compiled", "replay_ok", "replay_failed", "rejected", "stale"}
    step = s["$defs"]["step"]
    assert step["additionalProperties"] is False
    assert set(step["properties"]["action"]["enum"]) == ACTIONS
    assert set(step["properties"]["status"]["enum"]) == {"kept", "edited", "removed"}
    assert set(step["properties"]["exposure"]["enum"]) == {"public", "redacted", "skipped"}
    assert {"seq", "id", "prev", "action", "label", "target", "input", "exposure", "preview",
            "before_digest", "after_digest", "status", "original", "entry_digest"} <= set(step["required"])
    si = s["$defs"]["step_input"]
    assert si["additionalProperties"] is False
    assert set(si["properties"]) == {"slot", "value", "value_digest", "param", "format"}
    # 步骤/输入/顶层结构层面不存在 command/script/eval/args 等任意执行字段
    prop_names = set(step["properties"]) | set(si["properties"]) | set(s["properties"])
    assert not (prop_names & {"command", "script", "eval", "args", "keylog", "clipboard", "screenshot"})
    rp = _load("nf-recipe-recording-replay")
    assert rp["properties"]["fresh_root"]["const"] is True
    fail = rp["properties"]["failure"]["oneOf"][1]["required"]
    assert {"seq", "code", "message", "fix", "expected", "actual"} <= set(fail)
    rstep = rp["$defs"]["replay_step"]["properties"]["status"]["enum"]
    assert rstep == ["match", "mismatch", "dependency_missing"]
    ck = _load("nf-recipe-recording-check")
    assert set(ck["properties"]["verdict"]["enum"]) == {"verified", "blocked", "stale"}
    assert {"chain_ok", "dependencies_ok", "digest_ok", "base_ok", "issues", "dependencies"} <= set(ck["required"])


def test_digest_formula_sensitive_tokens_and_docs_consistent():
    src = (REPO / "app" / "core" / "src" / "recording.rs").read_text(encoding="utf-8")
    for token in ("nf-recipe-recording-id/1", "nf-recording-state-projection/1", "nf-recording-state/1",
                  "nf-recording-pack/1", "nf-recipe-recording-plan/1", "[redacted:sha256:", "SENSITIVE_TOKENS",
                  '"recording_digest", "state", "recipe", "started_at", "stopped_at"', "fn compute_recording_digest",
                  "fn state_projection", "fn run_replay", "fn dependency_error", '[redacted]'):
        assert token in src, token
    contract = (REPO / "app" / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    for token in ("recording_digest = digest_value(body)", "nf-recording-state-projection/1",
                  "nf-recipe-recording-plan/1", "nf-recipe-recording/1", "nf-recipe-recording-replay/1",
                  "nf-recipe-recording-check/1", "NF-REC-002", "NF-REC-007", "NF-REC-011", "recipe-recording",
                  "value_digest", "derived_from.oneOf", "[redacted:sha256:", "不写 recipe-examples"):
        assert token in contract, token
    cli = (REPO / "app" / "docs" / "CLI.md").read_text(encoding="utf-8")
    for token in ("nf record", "recording-start", "recording-step", "recording-replay", "recording-save",
                  "● 录制中 · N 步", "NF-REC-008", "NF-REC-011", "recompile", "nf-recipe-recording/1",
                  "此字段不写入录制"):
        assert token in cli, token
    # 文档里的动作/状态词表与 schema 一致（防漂移）
    assert '"slot.set"' in src and '"slot.edit"' in src and '"param.set"' in src
    schema_text = (SCHEMA / "nf-recipe-recording.schema.json").read_text(encoding="utf-8")
    assert all(a in schema_text for a in ACTIONS)


def test_schema_fixtures_cover_recording_schemas():
    for n in NAMES:
        assert list((REPO / "app" / "fixtures" / "schema" / "valid" / n).glob("*.json")), n
        assert len(list((REPO / "app" / "fixtures" / "schema" / "invalid" / n).glob("*.json"))) >= 2, n
    expected = json.loads((REPO / "app" / "fixtures" / "schema" / "invalid" / "EXPECTED.json").read_text(encoding="utf-8"))
    for rel, entry in expected["fixtures"].items():
        if rel.startswith("invalid/" + "nf-recipe-recording"):
            assert entry["schema"] in NAMES and entry["codes"], rel
            assert all(c.startswith("NF-REC-") for c in entry["codes"]), (rel, entry["codes"])


def test_recording_errors_never_interpolate_values_in_source():
    src = (REPO / "app" / "core" / "src" / "recording.rs").read_text(encoding="utf-8")
    # param 校验错误不回显 issue.message（可能含值原文）；CLI step 错误也不回显 --value
    assert "issue.message 拼进来" in src or "不把 issue.message 拼进来" in src
    cli = (REPO / "app" / "cli" / "nf_app" / "commands" / "record_cmd.py").read_text(encoding="utf-8")
    assert "sk-TOPSECRET" not in cli
    # 错误消息里不把 input["value"] 插值进 format!
    for line in src.splitlines():
        if "with_message" in line or '"message"' in line:
            assert "input[" not in line and "input.get" not in line, line
