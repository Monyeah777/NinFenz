"""nf-tool-spec 校验：schema + ops 已登记。"""

from __future__ import annotations

import json

import pytest

from nf_app.errors import AppError
from nf_app.tool_spec import validate_tool_spec


def _spec(ops=("draft-create",)) -> dict:
    return {"schema": "nf-tool-spec/1", "id": "tool-weekly", "version": "1.0.0", "title": "周报",
            "description": "d", "ops": list(ops), "effect": "write", "risk": "R2",
            "scopes": ["draft", "export"], "reversible": True}


def test_valid_spec() -> None:
    out = validate_tool_spec(_spec())
    assert out["ok"] is True
    assert out["ops"] == ["draft-create"]


def test_unknown_op_rejected() -> None:
    with pytest.raises(AppError) as exc:
        validate_tool_spec(_spec(("no-such-op",)))
    assert exc.value.code == "NF-E-002"


def test_schema_invalid_rejected() -> None:
    s = _spec()
    s["ops"] = []
    with pytest.raises(AppError) as exc:
        validate_tool_spec(s)
    assert exc.value.code == "NF-E-002"


def test_cli_validate(tmp_path) -> None:
    from conftest import run_cli
    p = tmp_path / "tool.json"
    p.write_text(json.dumps(_spec()), encoding="utf-8")
    env = run_cli("dev", "tool", "validate", "--spec", str(p), "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["ops"] == ["draft-create"]


def test_cli_tool_run(tmp_path) -> None:
    from conftest import run_cli
    p = tmp_path / "tool.json"
    p.write_text(json.dumps(_spec(("canonical",))), encoding="utf-8")
    env = run_cli("dev", "tool", "run", "--spec", str(p), "--input", '{"value":{"b":1,"a":2}}', "--approve", "--json").envelope()
    assert env["ok"] is True
    assert env["result"]["steps"][0]["result"]["canonical"] == '{"a":2,"b":1}'
