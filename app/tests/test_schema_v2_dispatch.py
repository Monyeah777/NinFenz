"""graph/2 · plan/2 的 Python 侧选件（与核心 `schema::auto_name` 同表）。

为什么单独钉：Rust 侧是手写关键字子集校验器，Python 侧是真 jsonschema；两处都按
「文档自述的 schema 版本」选文件，必须选到同一份，否则同一夹具在两端一个过一个不过。
"""

from __future__ import annotations

import json
from pathlib import Path

from nf_app.schemas import resolve_stem, validate

APP = Path(__file__).resolve().parents[1]
VALID = APP / "fixtures" / "schema" / "valid"


def _load(rel: str) -> dict:
    return json.loads((VALID / rel).read_text(encoding="utf-8"))


def test_v2_family_maps_to_v2_file() -> None:
    graph = _load("nf-pipeline-graph-v2/minimal.json")
    plan = _load("nf-assembly-plan-v2/minimal.json")
    assert resolve_stem("nf-pipeline-graph", graph) == "nf-pipeline-graph-v2"
    assert resolve_stem("nf-assembly-plan", plan) == "nf-assembly-plan-v2"


def test_v1_stays_on_v1_file() -> None:
    graph = _load("nf-pipeline-graph/minimal.json")
    assert resolve_stem("nf-pipeline-graph", graph) == "nf-pipeline-graph"


def test_v2_fixtures_pass_python_validation() -> None:
    assert validate("nf-pipeline-graph", _load("nf-pipeline-graph-v2/minimal.json")) == []
    assert validate("nf-assembly-plan", _load("nf-assembly-plan-v2/minimal.json")) == []


def test_v1_doc_does_not_borrow_v2_schema() -> None:
    # 反证：v1 图在 v2 文件下会因 schema const 不符被拒（选件没有退化成「都过」）
    graph = _load("nf-pipeline-graph/minimal.json")
    assert validate("nf-pipeline-graph-v2", graph) != []
