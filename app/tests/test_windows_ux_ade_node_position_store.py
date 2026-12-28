"""P17: manual ADE node positions persist keyed by graph digest and are clamped on load."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "WorkbenchLayoutStore.cs"
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.NodeCanvas.cs"
AGENT = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.Agent.cs"


def test_ade_manual_node_positions_persist_by_graph_digest() -> None:
    core = CORE.read_text(encoding="utf-8")
    assert "public sealed class NodeCanvasPositionStore" in core
    assert "workbench-node-canvas.json" in core
    assert "Math.Clamp(point.X, 0, 4000)" in core and "Math.Clamp(point.Y, 0, 20000)" in core
    page = PAGE.read_text(encoding="utf-8")
    assert "private readonly NodeCanvasPositionStore _adePositionStore = new();" in page
    assert "SaveAdeCanvasPositions();" in page
    agent = AGENT.read_text(encoding="utf-8")
    assert "_adePositionStore.Load(_adeGraphDigest)" in agent


def test_pane_reset_preserves_positions_and_arrange_only_resets_current_graph() -> None:
    xaml = (ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml.cs").read_text(encoding="utf-8")
    block = xaml.split("private void OnResetLayout", 1)[1].split("private void OnCollapseLeft", 1)[0]
    assert "ResetAdeCanvasLayout();" not in block
    page = PAGE.read_text(encoding="utf-8")
    assert "private void ResetAdeCanvasLayout()" in page and "_adePositionStore.ClearAll();" not in page
    assert "PushAdeViewUndo(_adeManualPositions.Keys);" in page
    assert "_adePositionStore.Save(_adeGraphDigest, _adeManualPositions)" in page
    core = CORE.read_text(encoding="utf-8")
    assert "public void ClearAll()" in core
