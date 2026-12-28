"""P19: node-move undo is a separate view undo, with its own button and stack; it never touches content undo."""
from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"
CANVAS = PAGES / "WorkbenchPage.NodeCanvas.cs"
XAML = PAGES / "WorkbenchPage.xaml"
CS = PAGES / "WorkbenchPage.xaml.cs"
AGENT = PAGES / "WorkbenchPage.Agent.cs"
RES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings"


def test_ade_move_undo_is_a_separate_view_stack() -> None:
    src = CANVAS.read_text(encoding="utf-8")
    moves = PAGES.joinpath("WorkbenchPage.NodeMoves.cs").read_text(encoding="utf-8")
    assert "Stack<Dictionary<string, NodeCanvasPoint?>> _adeViewUndoStack" in src
    assert "PushAdeViewUndo(new[] { id });" in moves
    assert "PushAdeViewUndo(keys);" in moves
    assert "PushAdeViewUndo(_adeManualPositions.Keys);" in src
    assert "private void OnAdeUndoViewMove(object sender, RoutedEventArgs e)" in src
    assert "_adeViewUndoStack.TryPop(out var changes)" in src
    assert "if (before.HasValue) _adeManualPositions[nodeId] = before.Value;" in src
    assert "else _adeManualPositions.Remove(nodeId);" in src
    assert "_adeViewUndoStack.Clear();" not in src
    # must not couple view undo to content/shell undo
    assert "ActionUndo" not in src and "UndoLink" not in src
    assert "AdeUndoMoveButton" in XAML.read_text(encoding="utf-8")
    assert "AdeUndoMoveButton.Label = undoMoveText;" in CANVAS.read_text(encoding="utf-8")
    assert "_adeViewUndoStack.Clear();" in AGENT.read_text(encoding="utf-8")
    for lang in ("zh-CN", "en-US"):
        root = ET.parse(RES / lang / "Resources.resw").getroot()
        names = {d.attrib["name"] for d in root.findall("data")}
        assert "UxCode_Workbench_AdeUndoMove" in names
        assert "UxCode_Workbench_AdeUndoMoveHelp" in names


def test_view_undo_removing_last_manual_position_removes_the_persisted_digest() -> None:
    core = (ROOT / "app" / "windows" / "src" / "NFStudio.App.Core" / "WorkbenchLayoutStore.cs").read_text(encoding="utf-8")
    assert "if (positions.Count == 0) doc.ByDigest.Remove(digest);" in core
    assert "else doc.ByDigest[digest] = positions.ToDictionary" in core


def test_view_redo_is_separate_and_survives_only_until_new_move() -> None:
    src = CANVAS.read_text(encoding="utf-8")
    assert "Stack<Dictionary<string, NodeCanvasPoint?>> _adeViewRedoStack" in src
    assert "private void OnAdeRedoViewMove(object sender, RoutedEventArgs e)" in src
    assert "_adeViewRedoStack.Push(Snapshot(changes.Keys));" in src
    assert "_adeViewRedoStack.Clear();" in src
    assert "AdeRedoMoveButton" in XAML.read_text(encoding="utf-8")
    assert "AdeRedoMoveButton.Label = redoMoveText;" in CANVAS.read_text(encoding="utf-8")


def test_view_undo_redo_announce_their_result() -> None:
    src = CANVAS.read_text(encoding="utf-8")
    assert 'AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeViewUndoDone");' in src
    assert 'AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeViewRedoDone");' in src
