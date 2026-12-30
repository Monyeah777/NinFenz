"""P17: ADE node cards can be manually moved by pointer; manual positions survive filter re-renders."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.NodeCanvas.cs"


def test_canvas_nodes_support_pointer_manual_position() -> None:
    src = PAGE.read_text(encoding="utf-8")
    assert "private readonly Dictionary<string, NodeCanvasPoint> _adeManualPositions = new();" in src
    for event in ("PointerPressed", "PointerMoved", "PointerReleased"):
        assert f"AddHandler({event}Event, new PointerEventHandler(OnAdeCanvasNode{event}), true)" in src
    assert "button.PointerCaptureLost += OnAdeCanvasNodePointerCaptureLost;" in src
    assert "button.PointerCanceled += OnAdeCanvasNodePointerCanceled;" in src
    cancelled = src.split("private void OnAdeCanvasNodePointerCanceled", 1)[1].split("private void OnAdeCanvasNodePointerCaptureLost", 1)[0]
    assert "CancelAdeMove();" in cancelled and "TryEnqueue" not in cancelled
    assert "sequence == _pointerSequence" in src
    assert "var final = e.GetCurrentPoint(AdeGraphCanvas).Position" in src
    assert "_adeManualPositions.TryGetValue(node.NodeId, out var manual)" in src
    moves = PAGE.with_name("WorkbenchPage.NodeMoves.cs").read_text(encoding="utf-8")
    assert "_adeManualPositions[id] = point;" in moves
    assert "PreviewMove(button, _adeDragStartLeft, _adeDragStartTop);" in moves
    assert "NodeCanvasPositionStore.Normalize(new(x, y))" in moves
    released = src.split("private void OnAdeCanvasNodePointerReleased", 1)[1]
    assert released.index("CommitMove();") < released.index("button.ReleasePointerCapture")
    assert "button.ReleasePointerCapture(e.Pointer);" in src
    assert "button.PreviewKeyDown += OnAdeCanvasNodeKeyDown;" in src
    assert "BrowseNearby(button, dx, dy)" in src and "VirtualKey.F2" in src
    assert "e.Key == VirtualKey.Left" in src and "e.Key == VirtualKey.Down" in src
    assert 'UxText.Get("UxCode_Workbench_NodeCanvasKeyboardHint")' in src
    assert "AutomationProperties.SetHelpText(button, canvasHelp);" in src
