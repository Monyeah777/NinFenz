"""E3 focus return: if the overlay opener disappeared, focus falls back to the page, not nowhere."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAV = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.Navigation.cs"


def test_close_overlay_falls_back_to_first_focusable_when_opener_is_gone() -> None:
    nav = NAV.read_text(encoding="utf-8")
    block = nav.split("private void CloseOverlays(bool restoreFocus)", 1)[1].split("private void RememberOverlayOpener", 1)[0]
    assert "opener is { IsLoaded: true, Visibility: Visibility.Visible }" in block
    assert "FocusManager.FindFirstFocusableElement(ContentFrame) is Control fallback" in block
    assert "fallback.Focus(FocusState.Programmatic);" in block
    assert "do not strand keyboard focus" in block
