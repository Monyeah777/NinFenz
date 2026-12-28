"""P17: ADE node cards can be manually moved by pointer; manual positions survive filter re-renders."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.NodeCanvas.cs"


def test_canvas_nodes_support_pointer_manual_position() -> None:
    src = PAGE.read_text(encoding="utf-8")
    assert "private readonly Dictionary<string, Windows.Foundation.Point> _adeManualPositions = new();" in src
    for hook in ("PointerPressed += OnAdeCanvasNodePointerPressed;", "PointerMoved += OnAdeCanvasNodePointerMoved;", "PointerReleased += OnAdeCanvasNodePointerReleased;", "PointerCaptureLost += OnAdeCanvasNodePointerCaptureLost;"):
        assert hook in src
    assert "_adeManualPositions.TryGetValue(node.NodeId, out var manual)" in src
    assert "_adeManualPositions[_adeView[index].NodeId] = new Windows.Foundation.Point" in src
    assert "button.ReleasePointerCapture(e.Pointer);" in src
    assert "button.KeyDown += OnAdeCanvasNodeKeyDown;" in src
    assert "e.Key == VirtualKey.Left" in src and "e.Key == VirtualKey.Down" in src
    assert 'UxText.Get("UxCode_Workbench_NodeCanvasKeyboardHint")' in src
    assert "AutomationProperties.SetHelpText(button, node.Ref + \" · \" + moveHint);" in src
