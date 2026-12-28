"""D1: generated order parameter text fields say what values mean (plain text, JSON numbers/bool, empty string)."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
UX = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "UiSurfaceBinder.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_parameter_text_fields_explain_input_semantics() -> None:
    src = UX.read_text(encoding="utf-8")
    assert 'UxText.Get("UxCode_OrderParam_TextFieldHint")' in src
    assert "PlaceholderText = textHint" in src
    assert "AutomationProperties.SetHelpText(tb, textHint);" in src
    assert "ToolTipService.SetToolTip(tb, textHint);" in src
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        names = {d.attrib["name"] for d in root.findall("data")}
        assert "UxCode_OrderParam_TextFieldHint" in names
