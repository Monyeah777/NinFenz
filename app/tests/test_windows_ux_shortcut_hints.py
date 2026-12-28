"""Windows UI shortcut hints must match the real Control+K binding."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"


def test_windows_search_hint_does_not_show_mac_command_symbol() -> None:
    xaml = (APP / "MainWindow.xaml").read_text(encoding="utf-8")
    assert re.search(r'<KeyboardAccelerator\s+Key="K"\s+Modifiers="Control"', xaml)
    assert 'Content="Ctrl+K 搜索"' in xaml
    assert "⌘K 搜索" not in xaml
    for lang, word in (("zh-CN", "Ctrl+K 搜索"), ("en-US", "Ctrl+K Search")):
        text = (APP / "Strings" / lang / "Resources.resw").read_text(encoding="utf-8")
        assert f"<value>{word}</value>" in text
        assert "⌘K" not in text
    core = (CORE / "Localization.cs").read_text(encoding="utf-8")
    assert '["shell.search_hint"] = "Ctrl+K Search"' in core
    assert "⌘K Search" not in core
