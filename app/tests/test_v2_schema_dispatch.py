"""v2 schema 必须走 `validate_auto` 分派（防"写死 v1"的 bug 再出现）。

背景：`assemble` 曾把 plan 校验写死成 `validate("nf-assembly-plan", …)`，而执行器/替换产出的
是 plan/2 —— 整条链路在装配这一步断掉，且所有测试都是绿的。

判据：凡是有 `-v2` 兄弟的 schema，核心源码里**不得**出现 `validate("<base>", …)` 的直接调用；
只允许 `validate_auto("<base>", …)`（按 schema 字段分派）。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = ROOT / "app" / "schema"
SRC_DIR = ROOT / "app" / "core" / "src"


def _v2_pairs() -> list[str]:
    pairs = []
    for f in sorted(SCHEMA_DIR.glob("*-v2.schema.json")):
        base = f.name[: -len("-v2.schema.json")]
        pairs.append(base)
    return pairs


def _rs_sources() -> list[Path]:
    return sorted(SRC_DIR.rglob("*.rs"))


@pytest.mark.parametrize("base", _v2_pairs())
def test_v2_schema_is_dispatched_not_hardcoded(base: str) -> None:
    direct = re.compile(r"\bvalidate\(\s*\"" + re.escape(base) + r"\"")
    offenders = []
    for path in _rs_sources():
        text = path.read_text(encoding="utf-8", errors="replace")
        if direct.search(text):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, (
        f"{base} 有 -v2 兄弟，但以下文件直接用 validate(\"{base}\")（应改 validate_auto）：{offenders}"
    )


def test_dispatch_helper_covers_both_versions() -> None:
    """`validate_auto` 的分派表必须真的把 base 映到 v2 兄弟上，否则上面那条是空判据。"""
    dispatch = (SRC_DIR / "schema" / "validate.rs").read_text(encoding="utf-8")
    for base in _v2_pairs():
        assert f'("{base}", true) => Some("{base}-v2")' in dispatch, f"{base} 未登记 v2 分派"
        assert f'("{base}", false) => Some("{base}")' in dispatch, f"{base} 未登记 v1 回退"
