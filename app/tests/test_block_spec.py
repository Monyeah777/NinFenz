"""nf-block-spec 校验：schema + 不覆盖内置块。"""

from __future__ import annotations

import json

import pytest

from nf_app.block_spec import validate_block_spec
from nf_app.errors import AppError


def _spec(type_: str = "case-card") -> dict:
    return {"schema": "nf-block-spec/1", "id": "blk-case", "version": "1.0.0", "title": "案例卡",
            "description": "d", "type": type_, "template": "### {{title}}",
            "exports": {"md": "### {{title}}"}, "a11y": {"role": "group"}}


def test_valid() -> None:
    assert validate_block_spec(_spec())["ok"] is True


def test_builtin_rejected() -> None:
    with pytest.raises(AppError) as exc:
        validate_block_spec(_spec("paragraph"))
    assert exc.value.code == "NF-E-002"


def test_missing_md_rejected() -> None:
    s = _spec()
    s["exports"] = {"html": "x"}
    with pytest.raises(AppError) as exc:
        validate_block_spec(s)
    assert exc.value.code == "NF-E-002"
