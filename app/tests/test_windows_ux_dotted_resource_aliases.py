"""Dotted code-domain resource keys need flat UxAlias_ mirrors because ResourceLoader rejects dotted names."""
from __future__ import annotations

import re
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"
UX = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "UxText.cs"


def _values(lang: str) -> dict[str, str]:
    root = ET.parse(RES / lang / "Resources.resw").getroot()
    return {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}


def test_dotted_code_keys_have_non_dotted_aliases_in_both_languages() -> None:
    for lang in ("zh-CN", "en-US"):
        vals = _values(lang)
        dotted = [k for k in vals if k and k[0].islower() and "." in k]
        assert len(dotted) == 97, (lang, len(dotted))
        for key in dotted:
            alias = "UxAlias_" + key.replace(".", "_")
            assert alias in vals, (lang, key, alias)
            assert vals[alias] == vals[key], (lang, key)
    src = UX.read_text(encoding="utf-8")
    assert "var alias = \"UxAlias_\" + key.Replace('.', '_');" in src
    assert "if (!key.Contains('.')) return null;" in src
