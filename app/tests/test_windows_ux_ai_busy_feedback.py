"""p6: AI generate shows a live busy message before awaiting the provider, not a dead disabled button."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "AiPage.xaml.cs"
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "AiPage.xaml"


def test_ai_generate_shows_busy_status_before_provider_wait() -> None:
    src = SRC.read_text(encoding="utf-8")
    block = src.split("private async void OnGenerate", 1)[1].split("private async void OnApply", 1)[0]
    assert "GenerateButton.IsEnabled = false;" in block
    assert 'StatusText.Text = UxText.Get("UxCode_Ai_GeneratingStatus");' in block
    assert block.index("UxCode_Ai_GeneratingStatus") < block.index("await provider.CompleteAsync")
    assert "finally" in block and "GenerateButton.IsEnabled = true;" in block
    assert 'AutomationProperties.LiveSetting="Polite"' in XAML.read_text(encoding="utf-8")

