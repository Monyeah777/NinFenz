"""D4: restored workbench session is labeled as session state, not proof that document text is saved."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.Ade.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_restored_workbench_session_is_distinguished_from_saved_text() -> None:
    src = PAGE.read_text(encoding="utf-8")
    block = src.split("private void RestoreSession()", 1)[1].split("private async Task ShowSessionConflictAsync", 1)[0]
    assert "var hadSession = " in block
    assert 'SetStatus(UxText.Get("UxCode_Workbench_SessionRestoredHint"));' in block
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        names = {d.attrib["name"] for d in root.findall("data")}
        assert "UxCode_Workbench_SessionRestoredHint" in names
