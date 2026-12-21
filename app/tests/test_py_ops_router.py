"""Phase0：Python 面 op 的共享路由（core.py_ops）与 CLI/matrix 真实性回归。

 - Python 面 PY_OPS（combo-workbench-* 13 + domain-pack-* 9 + Phase1 V7 只读 100）不走 Rust dispatch；
  曾因 dev run 无条件 core.call_ok 而报 NF-E-003，而 matrix 仍记 cli present。
- 锁定：名称/副作用的单一真源、两族读走通、业务错误统一转 PyOpError、
  matrix 的 cli present 必须同时有 catalog 映射与真实路由（Rust dispatch / Python py_ops）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from conftest import REPO

for _p in (str(REPO / "desktop" / "src"), str(REPO / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import py_ops  # noqa: E402
import nf_surface_matrix as sm  # noqa: E402
import nf_tools  # noqa: E402


def test_router_names_and_side_effects_are_single_source() -> None:
    from core import combo_workbench as cw
    from core import domain_pack_wizard as dpw
    from core import v7_readonly_ops as v7
    from core import v7_write_ops as v7w
    from core import v7_cli_readonly_auto as v7a
    from core import v7_cli_seeded_auto as v7s
    from core import v7_cli_fixture_zero_auto as v7z
    from core import v7_cli_write_auto as v7wa
    from core import v7_cli_write_seeded_auto as v7ws
    from core import v7_cli_write_discovered_auto as v7wd
    from core import v7_cli_multi_auto as v7ma
    expected = dict(cw.PY_OPS)
    expected.update(dpw.PY_OPS)
    expected.update(v7.PY_OPS)
    expected.update(v7w.PY_OPS)
    expected.update(v7a.PY_OPS)
    expected.update(v7s.PY_OPS)
    expected.update(v7z.PY_OPS)
    expected.update(v7wa.PY_OPS)
    expected.update(v7ws.PY_OPS)
    expected.update(v7wd.PY_OPS)
    expected.update(v7ma.PY_OPS)
    assert py_ops.side_effects() == expected
    assert set(py_ops.names()) == set(nf_tools.PY_OPS)
    assert len(py_ops.names()) == 287
    assert all(py_ops.is_python_op(n) for n in py_ops.names())
    assert not py_ops.is_python_op("canonical") and not py_ops.is_python_op(None)


def test_router_reads_both_families_and_wraps_errors(tmp_path: Path) -> None:
    listed = py_ops.run("combo-workbench-list", {"root": str(tmp_path)})
    assert listed["schema"] == "nf-combo-workbench-list/1"
    templates = py_ops.run("domain-pack-templates", {})
    assert templates["schema"] == "nf-domain-pack-template/1"
    with pytest.raises(py_ops.PyOpError) as ei:
        py_ops.run("domain-pack-show", {"root": str(tmp_path), "draft_id": "dpg_missing"})
    assert ei.value.code == "NF-DPW-002" and ei.value.exit_code == 2
    with pytest.raises(py_ops.PyOpError) as ei2:
        py_ops.run("combo-workbench-show", {"root": str(tmp_path), "workbench_id": "cwb_missing"})
    assert ei2.value.code == "NF-CWB-011"
    with pytest.raises(ValueError):
        py_ops.run("canonical", {})


def test_surface_matrix_cli_present_requires_real_route(tmp_path: Path, monkeypatch) -> None:
    """仅 agent-tools catalog 有映射不算 present；Rust dispatch arm / Python 路由才算。"""
    app = tmp_path / "app"
    app.mkdir()
    (app / "agent-tools.json").write_text(json.dumps({
        "schema": "nf-agent-tools/1",
        "pro": [
            {"name": "catalog-only-op", "ops": ["catalog-only-op"]},
            {"name": "rust-like-op", "ops": ["rust-like-op"]},
            {"name": "combo-workbench-catalog", "ops": ["combo-workbench-catalog"]},
        ],
    }), encoding="utf-8")
    ops = tmp_path / "app" / "core" / "src" / "ops"
    ops.mkdir(parents=True)
    (ops / "mod.rs").write_text(
        "pub fn dispatch(op: &str) {\n    match op {\n        \"rust-like-op\" => {}\n        _ => {}\n    }\n}\n",
        encoding="utf-8")
    inv = sm.scan_cli(tmp_path)
    assert "catalog-only-op" not in inv
    assert inv["rust-like-op"]["route"] == "rust"
    assert inv["rust-like-op"]["command"] == "python -m nf_app dev run --op rust-like-op"
    assert inv["rust-like-op"]["dispatch_source"] == "app/core/src/ops/mod.rs"
    # 若真实 Python 路由被拿掉，同名 catalog 映射也不得虚报 present。
    monkeypatch.setattr(sm, "_python_route_names", lambda root: set())
    inv2 = sm.scan_cli(tmp_path)
    assert "combo-workbench-catalog" not in inv2
