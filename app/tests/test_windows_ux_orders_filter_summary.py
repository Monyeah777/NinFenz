"""C3: Orders result summary must name the active search/status filters, not only show counts."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
VM = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "Domain" / "Orders" / "OrderListViewModel.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_orders_summary_names_active_filters() -> None:
    src = VM.read_text(encoding="utf-8")
    assert "public string ActiveFilterSummary" in src
    assert 'CoreUxText.Get("UxCode_OrderListVm_ActiveFilterSearch") + SearchText' in src
    assert 'CoreUxText.Get("UxCode_OrderListVm_ActiveFilterStatus") + FilterOptions[FilterIndex]' in src
    assert 'summary + " · " + active' in src
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        names = {d.attrib["name"] for d in root.findall("data")}
        assert "UxCode_OrderListVm_ActiveFilterSearch" in names
        assert "UxCode_OrderListVm_ActiveFilterStatus" in names
