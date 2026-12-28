"""P18: ambiguous short-text Workbench search/history buttons get descriptive accessible names."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CS = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.NodeCanvas.cs"


def test_workbench_short_search_history_buttons_have_descriptive_names() -> None:
    src = CS.read_text(encoding="utf-8")
    assert 'SetName(ClearSearchButton, UxText.Get("UxCode_Workbench_ClearSearchName"))' in src
    assert 'SetName(ClearHistoryButton, UxText.Get("UxCode_Workbench_ClearHistoryName"))' in src
    assert 'SetName(DeleteHistoryButton, UxText.Get("UxCode_Workbench_DeleteHistoryName"))' in src


def test_workbench_duplicate_short_labels_all_have_contextual_names() -> None:
    import collections
    import xml.etree.ElementTree as ET

    xaml = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages" / "WorkbenchPage.xaml"
    zh = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Strings" / "zh-CN" / "Resources.resw"
    root = ET.parse(xaml).getroot()
    data = {d.get("name") for d in ET.parse(zh).getroot().findall("data")}
    by_label = collections.defaultdict(list)
    for button in root.iter("{http://schemas.microsoft.com/winfx/2006/xaml/presentation}Button"):
        content = (button.get("Content") or "").strip()
        if not content:
            continue
        explicit = button.get("AutomationProperties.Name") or ""
        uid = button.get("{http://schemas.microsoft.com/winfx/2006/xaml}Uid") or ""
        resolved = bool(explicit) or bool(uid and f"{uid}.AutomationProperties.Name" in data)
        if not resolved:
            by_label[content].append(uid or content)
    duplicates = {label: ids for label, ids in by_label.items() if len(ids) >= 2}
    assert not duplicates, f"重复按钮文案缺上下文可访问名：{duplicates}"
