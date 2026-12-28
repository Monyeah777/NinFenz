"""C6: a zero-affected result is qualified in plain language and points at warnings/coverage completeness."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def _val(lang: str) -> str:
    root = ET.parse(RES / lang / "Resources.resw").getroot()
    return next(d.findtext("value") for d in root.findall("data") if d.attrib["name"] == "UxCode_Impact_NoAffected")


def test_zero_affected_message_is_qualified_and_not_jargon() -> None:
    z = _val("zh-CN")
    e = _val("en-US")
    assert "不代表未来新增引用安全" in z and "complete" in z and "warnings" in z
    assert "does not make future references safe" in e and "coverage is complete" in e
    assert "explicit none" not in z and "explicit none" not in e
