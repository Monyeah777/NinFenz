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
    assert "AdeRelationSummary(node.NodeId));" in AGENT.read_text(encoding="utf-8")
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        names = {d.attrib["name"] for d in root.findall("data")}
        assert "UxCode_Workbench_AdeRelDerivedFrom" in names
        assert "UxCode_Workbench_AdeRelPrefix" in names
