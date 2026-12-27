"""Stable Windows UX copy contract: shared helper + gate regression tests.

These tests pin the *contract* (resource keys owned by resw, key parity,
anchor tests using the helper), not the Chinese wording itself.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from conftest import REPO

TESTS = REPO / "app" / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))
import windows_ux_contract as ux  # noqa: E402

GATE = REPO / "scripts" / "windows_ux_contract_gate.py"


def _gate(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(GATE), *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


def test_ux_contract_gate_green() -> None:
    proc = _gate("--check", "--json")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    doc = json.loads(proc.stdout)
    assert doc["ok"] is True and doc["issues"] == []
    assert doc["catalogs"]["zh-CN"] == doc["catalogs"]["en-US"] > 1000
    assert doc["referenced_keys"] > 1000
    assert doc["anchor_files"] == 15 and doc["helper_anchor_files"] == 12
    assert doc["sample"]["zh"] and doc["sample"]["en"]


def test_ux_contract_gate_self_test() -> None:
    proc = _gate("--self-test", "--json")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    doc = json.loads(proc.stdout)
    assert doc["selftest"] is True and doc["problems"] == []


def test_resw_catalogs_have_key_parity() -> None:
    zh = ux.resw("zh-CN")
    en = ux.resw("en-US")
    assert set(zh) == set(en)
    assert len(zh) == len(en) > 1000
    for key in ("UxCode_Studio_EnterQuery", "UxCode_Studio_BadRegex", "UxCode_Studio_SearchTime"):
        assert zh[key].strip() and en[key].strip()
        assert ux.placeholders(zh[key]) == ux.placeholders(en[key])


def test_anchor_files_use_shared_helper_not_inline_resw_parse() -> None:
    assert len(ux.V6_ANCHOR_TEST_FILES) == 15
    assert len(ux.RESW_ANCHOR_TEST_FILES) == 12
    for name in ux.RESW_ANCHOR_TEST_FILES:
        text = (TESTS / name).read_text(encoding="utf-8")
        assert ux.inline_resw_parse_problems(text, name) == [], name
        assert "ux_copy(" in text and "Resources.resw" not in text, name


def test_helper_detects_contract_breaks() -> None:
    good = {"zh-CN": {"K": "请填 {0} 项"}, "en-US": {"K": "Fill {0} items"}}
    assert ux.key_problems("K", good) == []
    assert ux.key_problems("K", {"zh-CN": {"K": "x"}, "en-US": {}}), "missing en-US key"
    assert ux.key_problems("K", {"zh-CN": {"K": "x"}, "en-US": {"K": "  "}}), "empty catalog value"
    assert ux.key_problems("K", {"zh-CN": {"K": "请 {0}"}, "en-US": {"K": "Please {1}"}}), "placeholder mismatch"
    assert ux.referenced_key_problems(['var s = UxText.Get("NoSuchKey");'], {"zh-CN": {}, "en-US": {}})
    inline = 'zh = ET.parse(app / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw")\n'
    assert ux.inline_resw_parse_problems(inline, "t.py")
    migrated = "from windows_ux_contract import ux_copy\ncopy = ux_copy(cs)\n"
    assert ux.inline_resw_parse_problems(migrated, "t.py") == []


def test_helper_resolves_copy_through_real_resource_key() -> None:
    source = 'var s = UxText.Get("UxCode_Studio_EnterQuery");'
    assert ux.ux_keys(source) == ["UxCode_Studio_EnterQuery"]
    assert ux.ux_copy(source) == ux.copy_value("UxCode_Studio_EnterQuery")
    # Empty/missing key resolves to empty string here; the gate fails on it instead of silently passing.
    assert ux.ux_copy('var s = UxText.Get("Definitely_Missing_Key");') == ""
    assert ux.key_problems("Definitely_Missing_Key")