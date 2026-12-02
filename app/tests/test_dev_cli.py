"""Pro dev：Op Explorer + run_op。"""

from __future__ import annotations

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
