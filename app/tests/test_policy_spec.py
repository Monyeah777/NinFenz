"""nf-policy 校验：schema + 规则不重复。"""

from __future__ import annotations

import pytest

from nf_app.errors import AppError
from nf_app.policy_spec import validate_policy


def _spec() -> dict:
    return {"schema": "nf-policy/1", "id": "pol-strict", "version": "1.0.0", "title": "t",
            "description": "d", "rules": [{"subject": "op", "name": "audit-append", "decision": "ask", "risk": "R3", "scopes": ["project"]}]}


def test_valid() -> None:
    assert validate_policy(_spec())["ok"] is True


def test_empty_rules() -> None:
    s = _spec()
    s["rules"] = []
    with pytest.raises(AppError) as exc:
        validate_policy(s)
    assert exc.value.code == "NF-E-002"


def test_duplicate_rule() -> None:
    s = _spec()
    s["rules"].append(dict(s["rules"][0]))
    with pytest.raises(AppError) as exc:
        validate_policy(s)
    assert exc.value.code == "NF-E-002"
