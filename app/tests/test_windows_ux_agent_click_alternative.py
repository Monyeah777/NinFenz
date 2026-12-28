"""A3: 交给 Agent buttons provide a real non-drag path sharing the drag handoff flow."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CS = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml.cs"
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml"


def test_hand_to_agent_buttons_call_shared_async_handoff() -> None:
    src = CS.read_text(encoding="utf-8")
    assert "private async Task HandModuleToAgentAsync(string module)" in src
    assert "await HandModuleToAgentAsync(module);" in src
    for name in ("OnDragFormalToAgent", "OnDragToAgent"):
        block = src.split("private async void " + name, 1)[1].split("catch (Exception", 1)[0]
        assert "await HandModuleToAgentAsync(CurrentAgentModuleId());" in block
    assert "private string CurrentAgentModuleId()" in src
    xml = XAML.read_text(encoding="utf-8")
    assert xml.count('Content="交给 agent…"') == 5
    assert 'Content="拖给 agent"' not in xml
