"""App-facing op allowlist：形状、真源一致、无未知 op、生成器不漂移。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "app/fixtures/app/ops.json"
TOOLS = ROOT / "app/nf-tools.json"


def _load() -> dict:
    return json.loads(OPS.read_text(encoding="utf-8"))


def test_allowlist_shape() -> None:
    doc = _load()
    assert doc["schema"] == "nf-app-ops/1"
    assert doc["source"] == "app/nf-tools.json"
    assert doc["app_facing"], "app-facing 不能为空"
    assert len(doc["app_facing"]) == len(set(doc["app_facing"]))
    tools = {o["name"] for o in json.loads(TOOLS.read_text(encoding="utf-8"))["ops"]}
    assert doc["summary"]["total_ops"] == len(tools)
    assert doc["summary"]["app_facing"] == len(doc["app_facing"])
    assert doc["summary"]["engine_only"] == len(doc["engine_only"])
    tools = {o["name"] for o in json.loads(TOOLS.read_text(encoding="utf-8"))["ops"]}
    assert set(doc["app_facing"]) | set(doc["engine_only"]) <= tools
    assert not (set(doc["app_facing"]) & set(doc["engine_only"]))


def test_every_op_is_registered_and_side_effect_matches() -> None:
    doc = _load()
    tools = {o["name"]: o for o in json.loads(TOOLS.read_text(encoding="utf-8"))["ops"]}
    for row in doc["ops"]:
        assert row["name"] in tools, row["name"]
        assert row["side_effect"] == tools[row["name"]].get("side_effect", "unknown")
        assert row["surfaces"]
        assert "android" in row["surfaces"]
        assert row["android_sites"]


def test_generator_check_is_clean() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "app/scripts/app_ops.py"), "--check"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_feature_ops_are_known() -> None:
    """features.json 里已映射的 ops 必须是真实 op；P0 允许空。"""
    features = json.loads((ROOT / "app/fixtures/app/features.json").read_text(encoding="utf-8"))
    tools = {o["name"] for o in json.loads(TOOLS.read_text(encoding="utf-8"))["ops"]}
    for module in features["modules"]:
        for op in module.get("ops", []):
            assert op in tools, (module["id"], op)
