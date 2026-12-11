"""能力注册表与工具清单必须对齐：写 op 都要有最小能力，读 op 不许混进能力表。

为什么在 Python 侧测：`app/nf-tools.json` 是生成物（scripts/nf_tools.py），
Rust 侧只认 `protocol/capabilities.json`；两者漂移只有在仓库层看得到。
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "app" / "nf-tools.json"
CAPS = ROOT / "protocol" / "capabilities.json"


def _tools() -> dict:
    return json.loads(TOOLS.read_text(encoding="utf-8"))


def _caps() -> dict:
    return json.loads(CAPS.read_text(encoding="utf-8"))


def test_every_write_op_has_a_capability() -> None:
    mapping = _caps()["capabilities"]
    missing = [
        op["name"]
        for op in _tools()["ops"]
        if op["side_effect"] == "fs_write" and op["name"] not in mapping
    ]
    assert not missing, "会落盘的 op 没发能力（默认拒绝会让它彻底不可用）：" + ", ".join(missing)


def test_read_ops_are_not_in_the_capability_table() -> None:
    mapping = _caps()["capabilities"]
    side = {op["name"]: op["side_effect"] for op in _tools()["ops"]}
    wrong = [name for name in mapping if side.get(name) == "none"]
    assert not wrong, "只读 op 不该出现在能力表里：" + ", ".join(sorted(wrong))


def test_capability_names_are_stable_tokens() -> None:
    caps = _caps()
    assert caps["version"].startswith("cap-v"), caps["version"]
    names = set(caps["capabilities"].values())
    assert names, "能力表为空"
    for name in names:
        assert name.islower() and name.replace("-", "").isalnum(), f"能力名不规范：{name}"
    assert "read" not in names, "只读能力不需要授权，不该被登记"


def test_mapping_targets_existing_ops() -> None:
    known = {op["name"] for op in _tools()["ops"]}
    unknown = sorted(set(_caps()["capabilities"]) - known)
    assert not unknown, "能力表指向了不存在的 op：" + ", ".join(unknown)
