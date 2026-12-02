"""layout / eval 声明校验。"""

from __future__ import annotations

import pytest

from nf_app.errors import AppError
from nf_app.eval_spec import validate_eval
from nf_app.layout_spec import validate_layout


def _layout() -> dict:
    return {"schema": "nf-layout-spec/1", "id": "lay-report", "version": "1.0.0", "title": "t",
            "description": "d", "page": {"size": "A4"},
            "margins": {"top": 10, "bottom": 10, "left": 10, "right": 10},
            "font": {"family": "Noto", "size_pt": 11}, "line_height": 150}


def _eval() -> dict:
    return {"schema": "nf-eval/1", "id": "eval-draft", "version": "1.0.0", "title": "t",
            "description": "d", "tasks": [{"id": "e1", "input": "x"}],
            "metrics": ["contains"], "pass_threshold": 80}


def test_layout_valid() -> None:
    assert validate_layout(_layout())["ok"] is True


def test_layout_custom_needs_size() -> None:
    s = _layout()
    s["page"] = {"size": "custom"}
    with pytest.raises(AppError) as exc:
        validate_layout(s)
    assert exc.value.code == "NF-E-002"


def test_eval_valid() -> None:
    assert validate_eval(_eval())["tasks"] == 1


def test_eval_duplicate_task() -> None:
    s = _eval()
    s["tasks"].append(dict(s["tasks"][0]))
    with pytest.raises(AppError) as exc:
        validate_eval(s)
    assert exc.value.code == "NF-E-002"
