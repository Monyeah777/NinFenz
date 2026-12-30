"""P15: ADE node canvas draws its real graph edges behind cards and keeps them updated on move."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.NodeCanvas.cs"
CS = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml.cs"


def test_ade_canvas_draws_dependency_edge_lines() -> None:
    src = PAGE.read_text(encoding="utf-8")
    assert "Dictionary<WorkbenchGraphEdgeView, NodeConnector> _segments" in src
    assert "private readonly Dictionary<string, Button> _adeButtonById = new();" in src
    assert "private void RenderAdeEdgeLines()" in src
    assert "var sx = Canvas.GetLeft(from) + from.Width / 2;" in src
    assert "private static double EdgeBorderDistance(double ux, double uy, double width, double height)" in src
    assert "geometry.Figures.Add(Route);" in src and "geometry.Figures.Add(Arrow);" in src
    assert "connector.Head(end, direction, 0);" in src and "connector.Head(b, ux, uy);" in src
    assert "Canvas.SetZIndex(connector.Shape, active ? 0 : -1);" in src
    assert "Canvas.SetZIndex(card, selected ? 3 : related ? 2 : 1);" in src
    assert "EdgePath Shape = new() { IsHitTestVisible = false" in src
    assert "Shape.Opacity" not in src
    assert 'connector.Shape.Stroke = active ? NodeBrush("WbNodeAccent") : AdeEdgeBrush()' in src
    assert 'dict.TryGetValue("WbControlOutline", out var value)' in src
    assert "var themeKey = _layout.DarkTheme ? \"Dark\" : \"Light\";" in src
    cs = CS.read_text(encoding="utf-8")
    assert "RenderAdeEdgeLines();" in cs
    assert "Opacity = 0.6," not in src
    moves = PAGE.with_name("WorkbenchPage.NodeMoves.cs").read_text(encoding="utf-8")
    preview = moves.split("private void PreviewMove", 1)[1].split("private void EndMove", 1)[0]
    assert "RenderAdeEdgeLines();" not in preview
    assert "foreach (var edge in edges) DrawEdge(edge);" in preview
    assert "if (!_segments.TryGetValue(edge, out var connector))" in src
    assert "RouteAcross(connector, start, end, rail)" in src
    assert "path.Spine.Point = new(rail, end.Y - bend)" in src


def test_move_events_flush_once_per_frame_and_cancel_has_no_queued_motion() -> None:
    src = PAGE.read_text(encoding="utf-8")
    moves = PAGE.with_name("WorkbenchPage.NodeMoves.cs").read_text(encoding="utf-8")
    assert "if (!_moveFramePending)" in src
    assert "CompositionTarget.Rendering += OnMoveFrame" in src
    assert "CompositionTarget.Rendering -= OnMoveFrame" in src
    release = src.split("private void OnAdeCanvasNodePointerReleased", 1)[1]
    assert release.index("FlushPendingMove();") < release.index("CommitMove();")
    cancel = moves.split("private bool CancelAdeMove()", 1)[1]
    assert cancel.index("ClearPendingMove();") < cancel.index("PreviewMove(")
