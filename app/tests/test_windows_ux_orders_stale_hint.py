"""H5: a failed Orders refresh keeps the previous rows and explicitly labels them as the previous result."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "OrdersPage.xaml.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_failed_orders_refresh_labels_previous_result() -> None:
    src = PAGE.read_text(encoding="utf-8")
    block = src.split("catch (Exception ex)", 1)[1].split("App.ReportUiException", 1)[0]
    assert "_listVm is null" in block
    assert 'UxText.Get("UxCode_Orders_StaleResultHint")' in block
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        vals = {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}
        assert vals["UxCode_Orders_StaleResultHint"]
