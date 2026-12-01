"""SDIR 往返保真：markdown → `sdir-import` → `build-run(md)` → markdown。

为什么现在钉这条：App 侧要做「块级编辑 + 归属」，编辑器的工作对象就只能是 SDIR；而 SDIR 若不能
无损回到 markdown，任何块级编辑都会顺手把用户正文改样。所以先把「往返是否保真」量出来，
并明确记下唯一一处规范化（表格分隔行）。

口径：
- 标题/段落/列表/代码块/引用/行内标记：**逐字节一致**；
- 表格：单元格内容一致，但分隔行会被规范化为 `| --- | --- |`（语义等价，非字节等价）。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from conftest import run_core_raw

SAMPLES_BYTE_EXACT = {
    "headings_lists": "# 标题\n\n## 二级\n\n- 要点一\n- 要点二\n",
    "code_fence": "```python\nprint(1)\n```\n",
    "quote": "> 引用一句\n",
    "inline": "**粗** 与 *斜* 与 [链接](https://example.com)\n",
    "plain": "第一段。\n\n第二段。\n",
}

SAMPLE_TABLE = "| 指标 | 值 |\n|---|---|\n| A | 1 |\n"


def _call(core: Path, op: str, req: dict) -> dict:
    code, out, err = run_core_raw(core, op, req)
    env = json.loads(out.decode("utf-8"))
    assert env["exit"] == code, (op, env, err[:400])
    return env


def _roundtrip(core: Path, tmp_path: Path, md: str) -> str:
    sha = hashlib.sha256(md.encode("utf-8")).hexdigest()
    imported = _call(core, "sdir-import", {
        "markdown": md,
        "created_at": "2026-12-02T00:00:00Z",
        "source": {"kind": "file", "name": "a.md", "mime": "text/markdown", "bytes_sha": sha},
    })
    assert imported["ok"], imported
    out_dir = tmp_path / "out"
    out_dir.mkdir(exist_ok=True)
    built = _call(core, "build-run", {
        "sdir": imported["result"],
        "out_dir": str(out_dir),
        "outputs": [{"path": "result.md", "format": "md"}],
    })
    assert built["ok"], built
    target = out_dir / "result.md"
    assert target.is_file(), "build-run 应产出 result.md"
    return target.read_text(encoding="utf-8")


@pytest.mark.parametrize("name,md", sorted(SAMPLES_BYTE_EXACT.items()))
def test_roundtrip_is_byte_exact(core, tmp_path, name: str, md: str) -> None:
    assert _roundtrip(core, tmp_path, md) == md, f"{name} 往返后正文变了"


def test_table_roundtrip_normalizes_separator_only(core, tmp_path) -> None:
    got = _roundtrip(core, tmp_path, SAMPLE_TABLE)
    # 已知规范化：分隔行从 `|---|---|` 变成 `| --- | --- |`；单元格内容不变。
    assert "| A | 1 |" in got
    assert "| 指标 | 值 |" in got
    assert "| --- | --- |" in got, got
    assert got.replace("| --- | --- |", "|---|---|") == SAMPLE_TABLE
