"""P13: deleting an annotation is permanent, so the one-click delete must confirm with Close as the safe default."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "IadePage.xaml.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_annotation_delete_requires_safe_default_confirmation() -> None:
    src = PAGE.read_text(encoding="utf-8")
    start = src.index("private async void OnDeleteAnnotation")
    end = src.index("private void OnSearch", start)
    block = src[start:end]
    assert "await dialog.ShowAsync() != ContentDialogResult.Primary" in block
    assert "DefaultButton = ContentDialogButton.Close" in block
    assert "UxText.Get(\"UxCode_Iade_DeleteAnnotationTitle\")" in block
    assert "UxCode_Iade_DeleteAnnotationContent" in block
    assert "cannot be undone" in __import__("xml.etree.ElementTree", fromlist=["ET"]).parse(RES / "en-US" / "Resources.resw").getroot().findtext(".//data[@name='UxCode_Iade_DeleteAnnotationContent']/value")
