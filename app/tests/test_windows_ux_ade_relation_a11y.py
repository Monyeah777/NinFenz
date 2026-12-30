"""P18: the always-available ADE list includes readable relation names, not only the visual canvas."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
CANVAS = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.NodeCanvas.cs"
AGENT = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.Agent.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_ade_list_items_name_their_directed_relationships() -> None:
    canvas = CANVAS.read_text(encoding="utf-8")
    assert "private List<WorkbenchGraphEdgeView> _adeEdges = new();" in canvas
    for key in ("UxCode_Workbench_AdeRelContains", "UxCode_Workbench_AdeRelAnnotates", "UxCode_Workbench_AdeRelDerivedFrom", "UxCode_Workbench_AdeRelOutFormat", "UxCode_Workbench_AdeRelInFormat"):
        assert key in canvas
    assert "AdeGraphList.Items.Add(" in AGENT.read_text(encoding="utf-8")
    agent = AGENT.read_text(encoding="utf-8")
    assert "UxText.Format(\"UxCode_Workbench_AdeDepthFormat\", depthLevel)" in agent
    assert "AdeRelationSummary(node.NodeId));" in agent
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        names = {d.attrib["name"] for d in root.findall("data")}
        assert "UxCode_Workbench_AdeRelDerivedFrom" in names
        assert "UxCode_Workbench_AdeRelPrefix" in names


def test_canvas_buttons_also_include_relation_text_for_screen_readers() -> None:
    canvas = CANVAS.read_text(encoding="utf-8")
    assert "var relation = AdeRelationSummary(node.NodeId);" in canvas
    assert "var canvasHelp = node.Ref + relation + \" · \" + moveHint;" in canvas
    xaml = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    assert 'AutomationProperties.Name="ADE 自动布局节点画布"' in xaml


def test_ade_filter_status_is_a_polite_live_region() -> None:
    xaml = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml").read_text(encoding="utf-8")
    line = next(l for l in xaml.splitlines() if 'x:Name="AdeStatus"' in l)
    assert 'AutomationProperties.LiveSetting="Polite"' in line


def test_ade_canvas_node_selected_state_is_exposed() -> None:
    canvas = CANVAS.read_text(encoding="utf-8")
    assert "private void UpdateAdeCanvasSelection()" in canvas
    assert "AutomationProperties.SetItemStatus(card, state);" in canvas
    assert "var state = selected ? selectedText" in canvas
    assert "AutomationProperties.SetPositionInSet(button, index + 1);" in canvas
    assert "AutomationProperties.SetSizeOfSet(button, _adeView.Count);" in canvas
    assert 'UxText.Get("UxCode_Workbench_AdeNodeSelectedStatus")' in canvas
    assert "UpdateAdeCanvasSelection();" in AGENT.read_text(encoding="utf-8")


def test_selected_ade_node_detail_includes_depth_and_relations() -> None:
    agent = AGENT.read_text(encoding="utf-8")
    inspector = AGENT.with_name("WorkbenchPage.NodeInspector.cs").read_text(encoding="utf-8")
    assert "ShowNodeSelection();" in agent
    assert 'UxText.Format("UxCode_Workbench_AdeDepthFormat", node.Depth + 1)' in inspector
    assert 'node.Digest[..Math.Min(12, node.Digest.Length)]' in inspector
    assert 'ShowNodeLinks(node);' in inspector
