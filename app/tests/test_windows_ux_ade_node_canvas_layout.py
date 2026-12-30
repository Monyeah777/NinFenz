"""P17 first slice: read-only ADE node layout by depth left-to-right, synced with list selection."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.NodeCanvas.cs"
XAML = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml"
AGENT = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.Agent.cs"


def test_ade_depth_auto_layout_canvas_is_wired() -> None:
    xml = XAML.read_text(encoding="utf-8")
    assert '<Canvas x:Name="AdeGraphCanvas"' in xml
    assert 'HorizontalScrollBarVisibility="Auto"' in xml
    src = PAGE.read_text(encoding="utf-8")
    assert "var x = AdeLayoutPad + depth * (AdeCardWidth + AdeColumnGap);" in src
    assert "Canvas.SetLeft(button, x);" in src and "Canvas.SetTop(button, y);" in src
    assert "AdeGraphList.SelectedIndex = index;" in src
    assert 'ToolTipService.SetToolTip(button, NodeCaption(node) + " · " + node.Label + "\\n" + canvasHelp);' in src
    assert "var relation = AdeRelationSummary(node.NodeId);" in src
    assert "AutomationProperties.SetHelpText(button, canvasHelp);" in src
    agent = AGENT.read_text(encoding="utf-8")
    assert "RenderAdeCanvas();" in agent


def test_canvas_node_buttons_have_stable_automation_ids_for_uia() -> None:
    src = PAGE.read_text(encoding="utf-8")
    assert 'AutomationProperties.SetAutomationId(button, "AdeCanvasNode_" + node.NodeId);' in src
    assert "_adeView.IndexOf(" not in src
