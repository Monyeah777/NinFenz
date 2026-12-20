"""V7-42 form-a11y list：只读列出 root/form-a11y 下全部报告/预览/回执（复用 form_a11y.verify 的单件核验，零写）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import form_a11y as fa

LIST_SCHEMA = "nf-a11y-list/1"
LIST_FILE = "nf-a11y-list.schema.json"
LIST_CHECKS = list(fa.VERIFY_CHECKS)
SCAN_SUBDIRS = ("reports", "receipts", "previews")


def list_artifacts(root: Path | str | None = None) -> dict:
    """只读零写：汇总 root/form-a11y 下全部产物；坏/过期产物如实列出，不抛错、不修复。"""
    rootp = fa._root(root)
    items: list[dict] = []
    seen: set[str] = set()
    for sub in SCAN_SUBDIRS:
        d = rootp / fa.STORE_DIR / sub
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            try:
                if f.is_symlink() or not f.is_file():
                    continue
                key = str(f.resolve())
            except OSError:
                key = str(f)
            if key in seen:
                continue
            seen.add(key)
            items.append(fa._verify_artifact_path(f, rootp))
    invalid_n = sum(1 for it in items if not it["valid"] and not it["stale"])
    stale_n = sum(1 for it in items if not it["valid"] and it["stale"])
    valid_n = sum(1 for it in items if it["valid"])
    counts = {"artifacts": len(items), "valid": valid_n, "invalid": invalid_n, "stale": stale_n}
    res: dict[str, Any] = {
        "schema": LIST_SCHEMA,
        "items": items,
        "counts": counts,
        "ok": invalid_n == 0 and stale_n == 0,
        "checks": list(LIST_CHECKS),
    }
    res["list_digest"] = fa.digest(res)
    errs = fa._schema_errors(LIST_FILE, res)
    if errs:
        fa._err("NF-FAA-001", "list 结果不符合 " + LIST_SCHEMA + "：" + errs[0]["path"] + " " + errs[0]["message"])
    return res
