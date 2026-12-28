"""H5: failed Orders refresh tells the user the exact retry control in both languages."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_orders_stale_hint_names_retry_control() -> None:
    zh = ET.parse(RES / "zh-CN" / "Resources.resw").getroot()
    en = ET.parse(RES / "en-US" / "Resources.resw").getroot()
    z = next(d.findtext("value") for d in zh.findall("data") if d.attrib["name"] == "UxCode_Orders_StaleResultHint")
    e = next(d.findtext("value") for d in en.findall("data") if d.attrib["name"] == "UxCode_Orders_StaleResultHint")
    assert "「刷新」重试" in z
    assert "Select Refresh" in e
