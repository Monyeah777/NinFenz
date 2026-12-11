"""v4 扩展册机检：38 模块 × MVP/V1/V2 的 114 格逐格可复跑。

判据来源：`.nf-logs/research/NF-APP-生产优先大方案-v4-功能扩展册-2026-12-02.md`。
矩阵真源：`app/fixtures/v4/extensions.json`（每格 status/text/probes/tests/evidence/missing）。

状态口径（与 `results/app/V4_COMPLIANCE.md` 一致）：
- `done`：有**行为探针**在本机真实 core 上跑通（`app/scripts/v4_probes.py`）；
- `code`：Kotlin/Compose 侧由 JVM 单测守，本测试只校验测试文件与用例名存在（Gradle 由门禁跑）；
- `bounded`：实现有边界，`missing[]` 必须列清楚，且至少有一个探针或用例；
- `author`：只能真机/作者触发，`author` 字段写清原因；
- `out`：明确不进路线图，`out` 字段写清理由（v4 §0.3：V1/V2 是候选池，进路线图前按 v2 五级门槛筛）。

本测试不替代真机验收，也不把「代码存在」冒充「行为达标」。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

from conftest import REPO

MATRIX = REPO / "app" / "fixtures" / "v4" / "extensions.json"
sys.path.insert(0, str(REPO / "app" / "scripts"))

import v4_probes  # noqa: E402

LEVELS = ("MVP", "V1", "V2")
STATUSES = ("done", "code", "bounded", "todo", "author", "out")
EXPECTED_IDS = (
    [f"A{i}" for i in range(1, 13)]
    + [f"B{i}" for i in range(1, 11)]
    + [f"C{i}" for i in range(1, 11)]
    + [f"D{i}" for i in range(1, 7)]
)


def _load() -> dict:
    assert MATRIX.is_file(), f"缺少 v4 矩阵：{MATRIX}"
    return json.loads(MATRIX.read_text(encoding="utf-8"))


def _cells(doc: dict) -> list[tuple[str, str, dict]]:
    out: list[tuple[str, str, dict]] = []
    for module in doc["modules"]:
        for level in LEVELS:
            out.append((module["id"], level, module["levels"][level]))
    return out


def test_matrix_shape_and_statuses() -> None:
    doc = _load()
    assert doc["schema"] == "nf-v4-extensions/1"
    ids = [m["id"] for m in doc["modules"]]
    assert ids == EXPECTED_IDS, f"38 个模块必须齐全且顺序固定：{ids}"
    cells = _cells(doc)
    assert len(cells) == 114, len(cells)
    for mid, level, cell in cells:
        assert cell["status"] in STATUSES, (mid, level, cell["status"])
        assert cell["text"].strip(), (mid, level, "text 为空")
        if cell["status"] == "done":
            assert cell.get("probes"), (mid, level, "done 必须挂行为探针")
        if cell["status"] == "code":
            assert cell.get("tests"), (mid, level, "code 必须挂 JVM 用例")
        if cell["status"] == "bounded":
            assert cell.get("missing"), (mid, level, "bounded 必须列 missing")
            assert cell.get("probes") or cell.get("tests"), (mid, level, "bounded 至少一个证据")
        if cell["status"] == "author":
            assert cell.get("author"), (mid, level, "author 必须写原因")
        if cell["status"] == "out":
            assert cell.get("out"), (mid, level, "out 必须写理由")
        for evidence in cell.get("evidence", []):
            assert (REPO / evidence).exists(), (mid, level, f"证据文件不存在：{evidence}")


def test_every_cell_has_acceptance() -> None:
    """v4 §7.4：每格至少一条验收；没有验收的扩展不进路线图。"""
    doc = _load()
    for mid, level, cell in _cells(doc):
        assert cell.get("accept", "").strip(), (mid, level, "缺 Given/When/Then 验收")
        assert len(cell["accept"].strip()) >= 8, (mid, level, cell["accept"])


def test_probe_names_exist() -> None:
    doc = _load()
    for mid, level, cell in _cells(doc):
        for name in cell.get("probes", []):
            assert name in v4_probes.PROBES, (mid, level, f"未知探针：{name}")


def test_code_cells_reference_real_tests() -> None:
    """`code` 格引用的 JVM 用例必须真实存在（文件 + 用例名）。"""
    doc = _load()
    seen = 0
    for mid, level, cell in _cells(doc):
        for ref in cell.get("tests", []):
            path_part, _, test_name = ref.partition("::")
            path = REPO / path_part
            assert path.is_file(), (mid, level, f"用例文件不存在：{path_part}")
            body = path.read_text(encoding="utf-8")
            assert test_name in body, (mid, level, f"{path_part} 里没有用例 {test_name}")
            seen += 1
    assert seen > 0


@pytest.mark.parametrize("name", sorted(v4_probes.PROBES))
def test_probe(name: str) -> None:
    """行为探针逐条跑真实核心；失败即该格不能标 done。"""
    detail = v4_probes.PROBES[name]()
    assert isinstance(detail, dict)
