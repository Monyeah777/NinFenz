"""Stable Windows UX copy contract helpers (read-only).

Display copy belongs to the WinUI resw catalogs and is referenced from C# by
resource key (UxText / CoreUxText). Tests read copy *through the key* so copy
edits only touch the catalog and never force a test rewrite. No product logic.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RESW_DIR = REPO / "app" / "windows" / "src" / "NFStudio.App" / "Strings"
LANGS = ("zh-CN", "en-US")

# Literal resource-key references from C# source: UxText.Get/Format("Key") or CoreUxText.Get/Format("Key").
UX_REF = re.compile(r'(?:UxText|CoreUxText)\.(?:Get|Format)\(\s*"([A-Za-z0-9_.\-]+)"')
_PLACEHOLDER = re.compile(r"\{(\d+)(?::[^}]*)?\}")

# The 15 files touched by the G-01 static-anchor closure (18 pytest node ids).
# The 12 that read resw copy MUST go through this helper; 57/58/59 only carried regenerated matrix counts.
V6_ANCHOR_TEST_FILES = (
    "test_v6_17_contract.py",
    "test_v6_18_contract.py",
    "test_v6_19_contract.py",
    "test_v6_21_contract.py",
    "test_v6_23_contract.py",
    "test_v6_41_e2e.py",
    "test_v6_42_e2e.py",
    "test_v6_44_e2e.py",
    "test_v6_45_e2e.py",
    "test_v6_48_e2e.py",
    "test_v6_57_e2e.py",
    "test_v6_58_e2e.py",
    "test_v6_59_e2e.py",
    "test_v6_60_e2e.py",
    "test_v6_61_e2e.py",
)

# Anchor files that carried inline resw parsing and must now use ux_copy().
RESW_ANCHOR_TEST_FILES = (
    "test_v6_17_contract.py",
    "test_v6_18_contract.py",
    "test_v6_19_contract.py",
    "test_v6_21_contract.py",
    "test_v6_23_contract.py",
    "test_v6_41_e2e.py",
    "test_v6_42_e2e.py",
    "test_v6_44_e2e.py",
    "test_v6_45_e2e.py",
    "test_v6_48_e2e.py",
    "test_v6_60_e2e.py",
    "test_v6_61_e2e.py",
)


@lru_cache(maxsize=None)
def resw(lang: str = "zh-CN") -> dict[str, str]:
    """Parse one WinUI Resources.resw catalog into {key: value}."""
    if lang not in LANGS:
        raise ValueError(f"unsupported resw locale: {lang!r}")
    root = ET.parse(RESW_DIR / lang / "Resources.resw").getroot()
    return {d.attrib.get("name", ""): (d.findtext("value") or "") for d in root.findall("data")}


def ux_keys(source: str) -> list[str]:
    """Ordered, de-duplicated resource keys referenced by UxText/CoreUxText in C# source."""
    seen: list[str] = []
    for key in UX_REF.findall(source):
        if key not in seen:
            seen.append(key)
    return seen


def copy_value(key: str, lang: str = "zh-CN") -> str:
    return resw(lang).get(key, "")


def ux_copy(*sources: str, lang: str = "zh-CN") -> str:
    """Resolve every UxText/CoreUxText key referenced by the given C# sources to catalog copy."""
    values = resw(lang)
    keys: list[str] = []
    for source in sources:
        for key in ux_keys(source):
            if key not in keys:
                keys.append(key)
    return "\n".join(values.get(k, "") for k in keys)


def placeholders(text: str) -> list[str]:
    return sorted({m.group(1) for m in _PLACEHOLDER.finditer(text)})


def key_problems(key: str, catalogs: dict[str, dict[str, str]] | None = None) -> list[str]:
    """Return catalog contract problems for one key (missing/empty or placeholder mismatch)."""
    catalogs = catalogs if catalogs is not None else {lang: resw(lang) for lang in LANGS}
    problems: list[str] = []
    for lang, values in catalogs.items():
        if key not in values:
            problems.append(f"{lang}: missing key {key}")
        elif not values[key].strip():
            problems.append(f"{lang}: empty value for {key}")
    if not problems:
        base = placeholders(catalogs[LANGS[0]][key])
        for lang in LANGS[1:]:
            if placeholders(catalogs[lang][key]) != base:
                problems.append(f"{lang}: placeholder mismatch for {key}: {placeholders(catalogs[lang][key])} != {base}")
    return problems


def referenced_key_problems(sources: list[str], catalogs: dict[str, dict[str, str]] | None = None) -> list[str]:
    """Collect contract problems for all literal UxText/CoreUxText keys referenced in sources."""
    catalogs = catalogs if catalogs is not None else {lang: resw(lang) for lang in LANGS}
    keys: list[str] = []
    for source in sources:
        for key in ux_keys(source):
            if key not in keys:
                keys.append(key)
    problems: list[str] = []
    for key in keys:
        problems.extend(key_problems(key, catalogs))
    return problems


def inline_resw_parse_problems(test_text: str, test_name: str) -> list[str]:
    """Anchors must not re-implement resw parsing; they call the shared helper instead."""
    problems: list[str] = []
    if re.search(r"ET\.parse\([^\n]*Resources\.resw", test_text):
        problems.append(f"{test_name}: inline Resources.resw parse (use windows_ux_contract.ux_copy)")
    if "from windows_ux_contract import" not in test_text:
        problems.append(f"{test_name}: does not import shared windows_ux_contract helper")
    if "ux_copy(" not in test_text:
        problems.append(f"{test_name}: does not call ux_copy()")
    return problems
