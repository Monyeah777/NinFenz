"""F4 regressions: order-merge apply keeps the order lock through plan/receipt
and rollback is digest-guarded (never deletes a later writer's order)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from conftest import CLI_DIR, run_cli_inprocess as run_cli

sys.path.insert(0, str(CLI_DIR))
from nf_app import order_merge as om  # noqa: E402
from nf_app.commands import order_cmd as oc  # noqa: E402
from nf_app.errors import AppError  # noqa: E402

import test_v7_06_e2e as v706  # noqa: E402


def _apply(root: Path, oid: str, mid: str):
    return v706._cli(
        root, "apply", "--left", "po_left", "--right", "po_right", "--choices", v706.CHOICES_FULL,
        "--order-id", oid, "--id", mid, "--by", "human:alice", "--at", v706.AT2, "--confirm",
    )


def test_apply_holds_order_lock_through_receipt_and_rolls_back(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "root"
    v706._conflict_pair(root)
    oid, mid = "po_merged-fail", "om_0000000000000011"
    rpath = om.receipt_path(root, mid)
    op = root / "orders" / f"{oid}.json"
    real = om.write_json_atomic
    seen = {"lock_held": False}

    def failing(path, doc, *args, **kwargs):
        if Path(path) == rpath:
            with pytest.raises(AppError) as excinfo:
                with oc._locked(root / "orders", oid):
                    pass
            assert excinfo.value.code == "NF-ORD-008", "order lock must still be held while the receipt is written"
            seen["lock_held"] = True
            raise OSError("injected receipt write failure")
        return real(path, doc, *args, **kwargs)

    monkeypatch.setattr(om, "write_json_atomic", failing)
    with pytest.raises(OSError, match="injected receipt write failure"):
        _apply(root, oid, mid)
    assert seen["lock_held"]
    assert not op.exists(), "failed apply must roll back the order it wrote"
    assert not rpath.exists()
    assert not list(om.plans_root(root).glob("*.json")), "plan written by the failed apply must be rolled back"
    assert not (root / "orders" / f"{oid}.lock").exists(), "lock must be released after the failure"


def test_rollback_does_not_delete_foreign_updated_order(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "root"
    v706._conflict_pair(root)
    oid, mid = "po_merged-foreign", "om_0000000000000012"
    rpath = om.receipt_path(root, mid)
    op = root / "orders" / f"{oid}.json"
    real = om.write_json_atomic

    def failing(path, doc, *args, **kwargs):
        if Path(path) == rpath:
            current = json.loads(op.read_text(encoding="utf-8"))
            current["title"] = "changed by another writer"
            op.write_text(json.dumps(current, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
            raise OSError("injected receipt write failure")
        return real(path, doc, *args, **kwargs)

    monkeypatch.setattr(om, "write_json_atomic", failing)
    with pytest.raises(OSError, match="injected receipt write failure"):
        _apply(root, oid, mid)
    assert op.exists(), "rollback must not delete a version whose digest is not ours"
    assert json.loads(op.read_text(encoding="utf-8"))["title"] == "changed by another writer"
    assert not rpath.exists()
    assert not (root / "orders" / f"{oid}.lock").exists()
