#!/usr/bin/env python3
"""Stable Windows UX copy contract gate.

Why: v6 static anchors used to re-copy Chinese display strings by hand. A copy
edit (UX P0-1) then broke 18 anchors that were not behaviour regressions. The
contract is now the resource key: C# references UxText/CoreUxText keys, the
resw catalogs own the copy. This gate proves (a) every literal key referenced
from Windows C# exists non-empty in zh-CN and en-US with the same {n}
placeholders, (b) resw key sets are at parity, (c) the 12 relocated v6 anchors
use the shared helper instead of re-parsing resw inline, and (d) the helper
detects injected contract breaks (self-test).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TESTS = REPO / "app" / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))
try:
    import windows_ux_contract as ux  # noqa: E402
except ImportError:
    print("✗ 缺 app/tests/windows_ux_contract.py（修复指引：恢复该测试辅助模块）", file=sys.stderr)
    raise SystemExit(2)


def _csharp_sources() -> list[str]:
    roots = [
        REPO / "app" / "windows" / "src" / "NFStudio.App",
        REPO / "app" / "windows" / "src" / "NFStudio.App.Core",
    ]
    return [p.read_text(encoding="utf-8", errors="replace") for root in roots for p in sorted(root.rglob("*.cs"))]


def check() -> dict:
    issues: list[str] = []
    zh = ux.resw("zh-CN")
    en = ux.resw("en-US")
    for key in sorted(set(zh) ^ set(en)):
        where = "zh-CN" if key in zh else "en-US"
        issues.append(f"catalog parity: {key} only in {where}")
    sources = _csharp_sources()
    issues.extend(ux.referenced_key_problems(sources))
    referenced = sorted({k for s in sources for k in ux.ux_keys(s)})
    for name in ux.V6_ANCHOR_TEST_FILES:
        if not (TESTS / name).is_file():
            issues.append(f"anchored v6 test missing: {name}")
    for name in ux.RESW_ANCHOR_TEST_FILES:
        path = TESTS / name
        if path.is_file():
            issues.extend(ux.inline_resw_parse_problems(path.read_text(encoding="utf-8"), name))
    sample_key = "UxCode_Studio_EnterQuery"
    if not ux.copy_value(sample_key).strip():
        issues.append(f"helper cannot resolve real catalog key {sample_key}")
    return {
        "schema": "nf-windows-ux-contract-gate/1",
        "ok": not issues,
        "issues": issues,
        "catalogs": {"zh-CN": len(zh), "en-US": len(en)},
        "referenced_keys": len(referenced),
        "anchor_files": len(ux.V6_ANCHOR_TEST_FILES),
        "helper_anchor_files": len(ux.RESW_ANCHOR_TEST_FILES),
        "sample": {"key": sample_key, "zh": ux.copy_value(sample_key, "zh-CN"), "en": ux.copy_value(sample_key, "en-US")},
    }


def self_test() -> dict:
    problems: list[str] = []
    good = {"zh-CN": {"K": "请填 {0} 项"}, "en-US": {"K": "Fill {0} items"}}
    if ux.key_problems("K", good):
        problems.append("self-test false positive on a valid key pair")
    if not ux.key_problems("K", {"zh-CN": {"K": "x"}, "en-US": {}}):
        problems.append("missing en-US key not detected")
    if not ux.key_problems("K", {"zh-CN": {"K": "x"}, "en-US": {"K": "  "}}):
        problems.append("empty catalog value not detected")
    if not ux.key_problems("K", {"zh-CN": {"K": "请 {0}"}, "en-US": {"K": "Please {1}"}}):
        problems.append("placeholder mismatch not detected")
    if not ux.referenced_key_problems(['var s = UxText.Get("NoSuchKey");'], {"zh-CN": {}, "en-US": {}}):
        problems.append("referenced missing key not detected")
    inline = (
        'import xml.etree.ElementTree as ET\n'
        'zh = ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw")\n'
    )
    if not ux.inline_resw_parse_problems(inline, "t.py"):
        problems.append("inline resw parse not detected")
    migrated = "from windows_ux_contract import ux_copy\ncopy = ux_copy(cs)\n"
    if ux.inline_resw_parse_problems(migrated, "t.py"):
        problems.append("valid helper usage flagged")
    return {"schema": "nf-windows-ux-contract-gate-selftest/1", "selftest": not problems, "problems": problems}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        result = self_test()
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["selftest"] else 1
    result = check()
    if args.json or args.check:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print("windows-ux-contract:", "ok" if result["ok"] else "FAILED")
        for issue in result["issues"][:40]:
            print(" -", issue)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())