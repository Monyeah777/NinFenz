"""订单写入口审计回归：统一订单锁 + 可选内容 CAS 的覆盖不倒退。

审计表见 results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-JSONNODE-CAS-REPORT.md：
- CLI order edit/release/revise/close/archive/run/resume/recover-runs + params set + mapping archive
  都在 order_cmd._locked(orders/<id>.lock nf-file-lock/1) 内读改写，并接受可选 --if-match-digest
  （内容 CAS，不符 NF-ORD-004 exit 3 零写；不传时保持既有行为）。
- 新建派生/模板/系列订单的写入口在同一把 orders/<id>.lock 内复核不存在（CAS 不适用：目标文件尚不存在）。
- Rust core 写入口（recipe-migration-*/form-template-start/form-sample-open/start-start）使用同一路径
  orders/<id>.lock 的 legacy O_EXCL 锁，与 order_cmd._locked 的 legacy 分支按 pid 互斥；migration 另有
  expected_preview_digest + 锁内 canonical_digest 复核的内容 CAS。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from conftest import REPO
from nf_app.errors import AppError


def _src(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def _method_block(src: str, signature: str) -> str:
    start = src.index(signature)
    return src[start:start + 6000]


def test_cli_order_mutators_accept_optional_digest_cas():
    cli = _src("app/cli/nf_app/cli.py")
    # 9 个 order 写/恢复 leaf + params set + mapping archive = 10 个可选内容 CAS 旗标
    assert cli.count(
        'p.add_argument("--if-match-digest", dest="expected_digest"') >= 10
    order = _src("app/cli/nf_app/commands/order_cmd.py")
    assert "def _guard_expected_digest(" in order
    assert 'extra.pop("expected_digest", None)' in order
    assert '"NF-ORD-004"' in order
    assert "_guard_expected_digest(_check, extra)" in order
    param = _src("app/cli/nf_app/commands/param_cmd.py")
    assert 'order_cmd._mutate(root, args.order_id, "order-edit", {}, prepare=_prepare)' in param
    mapping = _src("app/cli/nf_app/commands/mapping_cmd.py")
    assert 'expected_digest = getattr(args, "expected_digest", None)' in mapping
    assert 'order_cmd._guard_expected_digest(order_cmd._check_order(doc), {"expected_digest": expected_digest})' in mapping
    # 写仍在统一锁内（锁内重读 + 写）
    archive = mapping[mapping.index("def cmd_archive("):]
    assert "with order_cmd._locked(order_cmd._orders_dir(root), args.order_id):" in archive
    assert "write_json_atomic(path, res[\"order\"], canonical=True)" in archive


def test_derived_order_creators_use_unified_order_lock():
    pt = _src("app/cli/nf_app/production_template.py")
    helper = pt[pt.index("def _lock_order_file("):]
    helper = helper[:helper.index("\n# ---") if "\n# ---" in helper else len(helper)]
    assert 'with order_cmd._locked(Path(root) / "orders", order_id) as lock:' in helper
    assert "os.O_EXCL" not in helper
    assert '_order_cmd._locked(root / "orders", oid):' in _src("app/cli/nf_app/production_series.py")
    for rel, needle in [
        ("app/cli/nf_app/order_branch.py", 'with _order_cmd._locked(root / "orders", oid):'),
        ("app/cli/nf_app/order_merge.py", 'with _order_cmd._locked(root / "orders", oid):'),
        ("app/cli/nf_app/watch.py", 'with _order_cmd._locked(root / "orders", cid):'),
    ]:
        assert needle in _src(rel), rel


def test_csharp_order_writers_use_order_file_lock_and_cas():
    src = _src("app/windows/src/NFStudio.App.Core/ProductionOrderService.cs")
    for sig in ("public CoreResponse CreateDraft(", "public CoreResponse GoalProposalCreate("):
        block = _method_block(src, sig)
        assert "OrderFileLock.TryAcquire(_root, id, out var busyDetail)" in block, sig
        assert "File.Move(temp, path, false)" in block, sig
        assert "NF-ORD-008" in block and "NF-ORD-009" in block, sig
    setp = _method_block(src, "public CoreResponse SetParams(")
    assert "OrderFileLock.TryAcquire(_root, orderId, out var busyDetail)" in setp
    assert "SetParamsLocked(path, raw, doc, values, expectedRevision, expectedDigest)" in setp
    assert "expectedDigest" in src[src.index("private CoreResponse CheckExpectedParamsVersion("):][:2500]
    assert 'return LockError("NF-ORD-004"' in src


def test_rust_core_order_mutators_keep_lock_and_content_guard():
    ru = _src("app/core/src/recipe_upgrade.rs")
    assert "fn acquire_order_lock" in ru and "create_new(true).open(&path)" in ru
    assert "expected_preview_digest" in ru
    assert 'head_now.canonical != s(&preview["order_ref"], "canonical_digest")' in ru
    ft = _src("app/core/src/form_templates.rs")
    assert "fn atomic_write_locked" in ft and "create_new(true).open(&lock)" in ft
    st = _src("app/core/src/start_state.rs")
    assert "fn write_order_new" in st and "create_new(true).open(&lock_path)" in st


def test_template_order_lock_helper_rejects_live_order_lock_and_cleans_up(tmp_path: Path):
    from nf_app.commands import order_cmd
    from nf_app import production_template as pt

    root = tmp_path / "data"
    oid = "po_locktest-0001"
    with order_cmd._locked(order_cmd._orders_dir(root), oid):
        with pytest.raises(AppError) as ei:
            with pt._lock_order_file(root, oid):
                pass
        assert ei.value.code == "NF-ORD-008"
    with pt._lock_order_file(root, oid) as lock_path:
        assert Path(lock_path).is_file()
    assert not list((root / "orders").glob("*.lock*"))
