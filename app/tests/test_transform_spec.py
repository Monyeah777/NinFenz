"""nf-transform 校验：schema + 只产 suggestion。"""

from __future__ import annotations

import pytest

from nf_app.errors import AppError
from nf_app.transform_spec import validate_transform


def _spec() -> dict:
    return {"schema": "nf-transform/1", "id": "tr-academic", "version": "1.0.0", "title": "学术语气",
            "description": "d", "kind": "tone", "input": "block", "output": "suggestion", "prompt_id": "tone-v1"}


def test_valid() -> None:
    assert validate_transform(_spec())["ok"] is True


def test_bad_kind() -> None:
    s = _spec()
    s["kind"] = "nope"
    with pytest.raises(AppError) as exc:
        validate_transform(s)
    assert exc.value.code == "NF-E-002"


def test_output_must_be_suggestion() -> None:
    s = _spec()
    s["output"] = "text"
    with pytest.raises(AppError) as exc:
        validate_transform(s)
    assert exc.value.code == "NF-E-002"
