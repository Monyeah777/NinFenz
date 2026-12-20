"""Pro dev：Op Explorer + run_op。"""

from __future__ import annotations

import json
from pathlib import Path

from conftest import run_cli


def test_dev_ops_lists_all() -> None:
    env = run_cli("dev", "ops", "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["count"] >= 115
    assert any(o["name"] == "draft-create" for o in env["result"]["ops"])


def test_dev_ops_filters_write() -> None:
    env = run_cli("dev", "ops", "--side-effect", "fs_write", "--json").envelope()
    assert env["ok"] is True
    assert all(o["side_effect"] == "fs_write" for o in env["result"]["ops"])


def test_dev_run_canonical() -> None:
    env = run_cli("dev", "run", "--op", "canonical", "--input", '{"value":{"b":1,"a":2}}', "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["canonical"] == '{"a":2,"b":1}'


def test_dev_run_unknown_denied() -> None:
    r = run_cli("dev", "run", "--op", "no-such-op", "--input", "{}", "--json")
    env = r.envelope()
    assert env["ok"] is False
    assert env["exit"] == 2


def test_dev_run_rejects_missing_required_before_core_with_pointer() -> None:
    env = run_cli("dev", "run", "--op", "capability-get", "--input", "{}", "--json").envelope()
    assert env["ok"] is False and env["exit"] == 2
    assert env["error"]["code"] == "NF-E-003"
    assert "/name" in env["error"]["message"]
    assert "缺少必填字段 name" in env["error"]["message"]
    assert "修复指引" in env["error"]["message"]


def test_dev_run_rejects_unknown_field_and_wrong_type_same_schema() -> None:
    extra = run_cli("dev", "run", "--op", "canonical", "--input",
                    '{"value":{"a":1},"zzz":2}', "--json").envelope()
    assert extra["exit"] == 2 and "/zzz" in extra["error"]["message"]
    assert "未登记的字段 zzz" in extra["error"]["message"]
    wrong = run_cli("dev", "run", "--op", "capability-get", "--input",
                    '{"name":123}', "--json").envelope()
    assert wrong["exit"] == 2 and "/name" in wrong["error"]["message"]
    assert "类型须为 string" in wrong["error"]["message"]


def _grant(tmp_path: Path, granted: list[str]) -> Path:
    path = tmp_path / "grant.json"
    path.write_text(json.dumps({
        "schema": "nf-capability-grant/1", "session": "dev-cli-test",
        "actor": {"kind": "human", "id": "tester"},
        "granted": granted, "denied": [],
    }), encoding="utf-8")
    return path


def test_dev_run_write_requires_consent_grant_and_same_cap_check(tmp_path: Path) -> None:
    req = '{"text":"来源摘录正文。"}'
    no_consent = run_cli("dev", "run", "--op", "source-add", "--input", req, "--json").envelope()
    assert no_consent["exit"] == 2 and no_consent["error"]["code"] == "NF-E-003"
    assert "--approve" in no_consent["error"]["fix"]
    no_grant = run_cli("dev", "run", "--op", "source-add", "--input", req,
                       "--approve", "--json").envelope()
    assert no_grant["exit"] == 1 and no_grant["error"]["code"] == "NF-AUTH-001"
    wrong = _grant(tmp_path, ["export"])
    denied = run_cli("dev", "run", "--op", "source-add", "--input", req, "--approve", "--json",
                     env={"NF_CAPABILITY_GRANT": str(wrong)}).envelope()
    assert denied["exit"] == 1 and denied["error"]["code"] == "NF-AUTH-001"
    allowed = _grant(tmp_path, ["audit"])
    ok = run_cli("dev", "run", "--op", "source-add", "--input", req, "--approve", "--json",
                 env={"NF_CAPABILITY_GRANT": str(allowed)}).envelope()
    assert ok["ok"] is True and ok["result"]["schema"] == "nf-source/1"


def test_dev_audit_list() -> None:
    env = run_cli("dev", "audit", "list", "--json").envelope()
    assert env["ok"] is True
    assert "audit-append" in env["result"]["ops"]
    assert env["result"]["count"] >= 10


def test_dev_audit_run_requires_approve() -> None:
    env = run_cli("dev", "audit", "run", "--op", "audit-append", "--input", "{}", "--json").envelope()
    assert env["ok"] is False
    assert env["exit"] == 2


def test_dev_schema_list() -> None:
    env = run_cli("dev", "schema", "list", "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["count"] >= 60
    assert "nf-draft" in env["result"]["names"]


def test_dev_schema_show() -> None:
    env = run_cli("dev", "schema", "show", "--name", "nf-draft", "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["properties"]["schema"]["const"] == "nf-draft/1"


def test_dev_run_python_op_combo_and_domain_reads_succeed() -> None:
    combo = run_cli("--json", "dev", "run", "--op", "combo-workbench-catalog", "--input", "{}").envelope()
    assert combo["ok"] is True, combo
    assert combo["result"]["schema"] == "nf-combo-workbench-catalog/1"
    assert combo["result"]["counts"]["packs"] >= 1
    dom = run_cli("--json", "dev", "run", "--op", "domain-pack-templates", "--input", "{}").envelope()
    assert dom["ok"] is True, dom
    assert dom["result"]["schema"] == "nf-domain-pack-template/1"


def test_dev_run_python_write_gate_and_business_error_through_shared_router(tmp_path: Path) -> None:
    req = '{"confirm":true}'
    no_consent = run_cli("dev", "run", "--op", "combo-workbench-save", "--input", req, "--json").envelope()
    assert no_consent["ok"] is False and no_consent["exit"] == 2
    assert no_consent["error"]["code"] == "NF-E-003" and "--approve" in no_consent["error"]["fix"]
    no_grant = run_cli("dev", "run", "--op", "combo-workbench-save", "--input", req,
                       "--approve", "--json").envelope()
    assert no_grant["ok"] is False and no_grant["exit"] == 1
    assert no_grant["error"]["code"] == "NF-AUTH-001"
    allowed = _grant(tmp_path, ["edit"])
    root = tmp_path / "root"
    root.mkdir()
    body = json.dumps({"confirm": True, "workbench_id": "cwb_0000000000000000", "root": str(root)})
    bad = run_cli("dev", "run", "--op", "combo-workbench-save", "--input", body, "--approve", "--json",
                  env={"NF_CAPABILITY_GRANT": str(allowed)}).envelope()
    assert bad["ok"] is False and bad["exit"] == 1
    assert bad["error"]["code"] == "NF-CWB-002", bad
