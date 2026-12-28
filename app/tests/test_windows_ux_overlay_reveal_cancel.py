"""F4: closing/switching overlays must cancel and finish their reveal storyboard."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APPEARANCE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.Appearance.cs"
NAV = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "MainWindow.Navigation.cs"


def test_overlay_reveal_is_cancelled_to_final_opacity_on_close() -> None:
    src = APPEARANCE.read_text(encoding="utf-8")
    assert "private FrameworkElement? _overlayRevealTarget;" in src
    assert "private void FinishOverlayReveal()" in src
    fn = src.split("private void FinishOverlayReveal()", 1)[1].split("}", 1)[0]
    assert "_overlayReveal?.Stop();" in fn
    assert "_overlayRevealTarget.Opacity = 1;" in fn
    play = src.split("private void PlayOverlayEntrance", 1)[1].split("private void FinishOverlayReveal", 1)[0]
    assert "FinishOverlayReveal();" in play
    assert "_overlayRevealTarget = overlay;" in play
    nav = NAV.read_text(encoding="utf-8")
    for splitter in ("private void CloseOverlays()\n    {\n", "private void CloseOverlays(bool restoreFocus)\n    {\n"):
        block = nav.split(splitter, 1)[1].split("    }", 1)[0]
        assert "FinishOverlayReveal();" in block
