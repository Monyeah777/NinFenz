"""P15: ADE node canvas draws its real graph edges behind cards and keeps them updated on move."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.NodeCanvas.cs"
CS = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml.cs"


def test_ade_canvas_draws_dependency_edge_lines() -> None:
    src = PAGE.read_text(encoding="utf-8")
    assert "private readonly List<Line> _adeEdgeLines = new();" in src
    assert "private readonly Dictionary<string, Button> _adeButtonById = new();" in src
    assert "private void RenderAdeEdgeLines()" in src
    assert "var sx = Canvas.GetLeft(from) + from.Width / 2;" in src
    assert "private static double EdgeBorderDistance(double ux, double uy, double width, double height)" in src
    assert "AddAdeEdgeSegment(x2, y2, baseX + sideX, baseY + sideY);" in src
    assert "private void AddAdeEdgeSegment(double x1, double y1, double x2, double y2)" in src
    assert "Canvas.SetZIndex(line, -1);" in src
    assert "IsHitTestVisible = false," in src
    assert "Opacity = 1, // WCAG 1.4.11" in src
    assert "Stroke = AdeEdgeBrush()," in src
    assert 'dict.TryGetValue("WbControlOutline", out var value)' in src
    assert "var themeKey = _layout.DarkTheme ? \"Dark\" : \"Light\";" in src
    cs = CS.read_text(encoding="utf-8")
    assert "RenderAdeEdgeLines();" in cs
    assert "Opacity = 0.6," not in src
    moves = PAGE.with_name("WorkbenchPage.NodeMoves.cs").read_text(encoding="utf-8")
    preview = moves.split("private void PreviewMove", 1)[1].split("private void EndMove", 1)[0]
    assert "RenderAdeEdgeLines();" not in preview
    assert "foreach (var edge in edges) DrawEdge(edge);" in preview
    assert "lines[index] ?? new Line" in src
