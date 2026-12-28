"""H2: restore the window onto the display area containing the saved bounds, not the new window's current monitor."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "App.xaml.cs"


def test_window_restore_uses_saved_position_display_area() -> None:
    src = APP.read_text(encoding="utf-8")
    block = src.split("private static void ApplyPlacement(Window window)", 1)[1].split("private static void SavePlacement", 1)[0] if "private static void SavePlacement" in src else src.split("private static void ApplyPlacement(Window window)", 1)[1].split("private static", 1)[0]
    assert "DisplayArea.GetFromPoint(" in block
    assert "saved.X + saved.Width / 2" in block
    assert "saved.Y + saved.Height / 2" in block
    assert "DisplayAreaFallback.Nearest" in block
    assert "WindowPlacement.Clamp(saved, wa.X" in block
