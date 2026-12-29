"""uxgpt-i: applying an AI suggestion is confirmed and disclosed as a model suggestion, not evidence."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "AiPage.xaml.cs"


def test_ai_apply_requires_confirmation_and_discloses_not_evidence() -> None:
    src = SRC.read_text(encoding="utf-8")
    block = src.split("private async void OnApply", 1)[1]
    assert "new ContentDialog" in block
    assert "DefaultButton = ContentDialogButton.Close" in block
    assert "if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;" in block
    assert "UxCode_Ai_ApplyDialogBody" in block and "not a verified fact" not in src
    assert "App.ReportUiException(uiEx, \"Ai.Apply\")" in block
    assert block.index("ShowAsync()") < block.index("workbench.SetText(")


def test_ai_apply_dialog_body_calls_suggestion_not_verified_evidence_in_both_languages() -> None:
    import xml.etree.ElementTree as ET
    for lang, phrase in (("zh-CN", "不是已核实的事实或来源"), ("en-US", "not a verified fact or source")):
        root = ET.parse(ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings" / lang / "Resources.resw").getroot()
        vals = {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}
        assert phrase in vals["UxCode_Ai_ApplyDialogBody"]

