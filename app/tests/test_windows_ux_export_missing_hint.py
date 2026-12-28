"""H5: export verification failure must explain recovery without implying an automatic re-export."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "ExportPage.xaml.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_export_missing_files_include_recovery_hint() -> None:
    src = PAGE.read_text(encoding="utf-8")
    assert 'if (results.Any(r => !r.Exists)) lines.Add(UxText.Get("UxCode_Export_MissingHint"));' in src
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        vals = {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}
        hint = vals["UxCode_Export_MissingHint"]
        assert "重新" in hint or "re-exported automatically" in hint


def test_export_missing_hint_does_not_auto_reexport() -> None:
    src = PAGE.read_text(encoding="utf-8")
    block = src.split("private void OnVerify", 1)[1].split("private bool CheckOutput", 1)[0]
    assert "OnExport(" not in block
    assert "OnExportAll(" not in block
