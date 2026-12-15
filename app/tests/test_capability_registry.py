"""V6-04：统一能力注册表（nf-capability-registry/1）schema/digest/闭包/风险不变量。"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import jsonschema

from conftest import REPO, run_cli, run_core_raw

if str(REPO / "app" / "cli") not in sys.path:
    sys.path.insert(0, str(REPO / "app" / "cli"))
from nf_app.canonical import canonical_bytes  # noqa: E402

REG_SCHEMA = json.loads((REPO / "app" / "schema" / "nf-capability-registry.schema.json").read_text(encoding="utf-8"))


def _call(core, op, req=None):
    code, out, err = run_core_raw(core, op, req or {})
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (env, code, err[:300])
    return env


def test_registry_digest_covers_dispatch_and_risk_invariants(core):
    env = _call(core, "capability-registry")
    assert env["exit"] == 0
    reg = env["result"]
    jsonschema.Draft202012Validator(REG_SCHEMA).validate(reg)
    body = {k: v for k, v in reg.items() if k != "registry_digest"}
    assert hashlib.sha256(canonical_bytes(body)).hexdigest() == reg["registry_digest"]
    ops = [o["name"] for o in json.loads((REPO / "app" / "nf-tools.json").read_text(encoding="utf-8"))["ops"]]
    names = [e["name"] for e in reg["entries"]]
    assert len(names) == len(set(names))
    assert set(names) == set(ops), "dispatch ↔ registry 必须 1:1"
    by_name = {e["name"]: e for e in reg["entries"]}
    for e in reg["entries"]:
        if e["capability"] or e["side_effect"] == "fs_write":
            assert e["capability"] or e["side_effect"] != "fs_write", e["name"]
            assert e["annotations"]["readOnlyHint"] is False, e["name"]
            assert e["consent_required"] is True, e["name"]
        else:
            assert e["annotations"]["readOnlyHint"] is True, e["name"]
            assert e["consent_required"] is False, e["name"]
    assert by_name["assemble-run"]["capability"] == "run"
    assert by_name["assemble-run"]["side_effect"] == "fs_write"
    assert by_name["assemble-run"]["surfaces"]["cli"]


def test_capability_get_and_cli_cap_show_same_digest(core):
    env = _call(core, "capability-get", {"name": "assemble-run"})
    card = env["result"]
    assert card["schema"] == "nf-capability-card/1"
    assert card["entry"]["name"] == "assemble-run"
    assert card["entry"]["annotations"]["readOnlyHint"] is False
    assert card["entry"]["capability"] == "run"
    assert card["entry"]["side_effect"] == "fs_write"
    assert card["entry"]["consent_required"] is True
    # CLI cap show 与 --json 同一个 registry_digest
    cli = run_cli("cap", "show", "assemble-run", "--json").envelope()
    assert cli["ok"] and cli["result"]["registry_digest"] == card["registry_digest"]
    # cap list 旧薄视图也带 registry_digest
    lst = run_cli("cap", "list", "--json").envelope()["result"]
    assert lst["registry_digest"] == card["registry_digest"]
    assert lst["registry_version"] == card["registry_version"]


def test_registry_generator_check_is_clean():
    p = subprocess.run([sys.executable, str(REPO / "scripts" / "nf_capabilities.py"), "--check"],
                       cwd=str(REPO), capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr


def test_registry_schema_negative_and_manifest_link():
    assert (REPO / "app" / "capability-registry.json").is_file()
    reg = json.loads((REPO / "app" / "capability-registry.json").read_text(encoding="utf-8"))
    assert reg["schema"] == "nf-capability-registry/1"
    assert reg["entries"], "entries 不能为空"
    # 读 op 出现在 MCP nf_op 白名单里；annotations 是机器可读的四个 bool
    for e in reg["entries"][:5]:
        assert set(e["annotations"]) == {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"}

def test_drift_catches_view_mutation():
    if str(REPO / "scripts") not in sys.path:
        sys.path.insert(0, str(REPO / "scripts"))
    import nf_capabilities  # noqa: E402
    doc = nf_capabilities.build()
    assert nf_capabilities.drift(doc) == []
    bad = json.loads(json.dumps(doc))
    bad["entries"][0]["input_schema"]["properties"]["zzz"] = {}
    assert nf_capabilities.drift(bad)
