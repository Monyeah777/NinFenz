"""F1/F2: evidence preview uses body text size and is not silently clipped at fixed max-height (worse at 200% text)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml"


def test_claim_preview_uses_body_size_and_does_not_clip() -> None:
    src = XAML.read_text(encoding="utf-8")
    line = next(l for l in src.splitlines() if 'x:Name="ClaimPreview"' in l)
    assert 'FontSize="14"' in line
    assert "MaxHeight" not in line
    assert "TextWrapping=\"Wrap\"" in line
