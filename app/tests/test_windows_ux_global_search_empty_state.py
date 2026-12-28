"""Search: a zero-hit query gets guidance and the meta/count live region is polite."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
NAV = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.Navigation.cs"
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.xaml"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_zero_hit_global_search_has_guidance_and_polite_meta() -> None:
    src = NAV.read_text(encoding="utf-8")
    assert "hits.Count == 0 && query.Trim().Length > 0" in src
    assert 'UxText.Get("UxCode_MainWindow_ShellSearchNoHits")' in src
    line = next(l for l in XAML.read_text(encoding="utf-8").splitlines() if 'x:Name="GlobalSearchMeta"' in l)
    assert 'AutomationProperties.LiveSetting="Polite"' in line
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        names = {d.attrib["name"] for d in root.findall("data")}
        assert "UxCode_MainWindow_ShellSearchNoHits" in names
