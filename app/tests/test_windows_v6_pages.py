"""V6 新增 49 页的逐页静态契约检查（不是功能/UIA 单测；是每页都有的接线判据）。"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "app" / "windows" / "src" / "NFStudio.App" / "Pages"

BASELINE_33 = {
    "ImportPage", "LibraryPage", "ProjectDetailPage", "SearchPage", "BlocksPage", "EditorPage",
    "ReaderPage", "OutlinePage", "ExportPage", "BatchPage", "BoardPage", "DeliveryPage",
    "PortablePage", "BackupPage", "ValidationPage", "ReviewPage", "CcosPage", "SecurityPage",
    "MergePage", "IncrementalPage", "MigrationPage", "PackPage", "RecipePage", "AiPage",
    "TranslatePage", "AgentPage", "StylePage", "SettingsPage", "PerformancePage", "SharePage",
    "WorkbenchPage", "IadePage", "CommandPalettePage",
}


def v6_pages() -> list[str]:
    all_pages = sorted(p.stem for p in PAGES.glob("*.xaml"))
    return [n for n in all_pages if n not in BASELINE_33]


def test_v6_page_count_is_49() -> None:
    pages = v6_pages()
    assert len(pages) == 49, f"V6 页数应为 49，实得 {len(pages)}"
    for name in pages:
        assert (PAGES / f"{name}.xaml").is_file() and (PAGES / f"{name}.xaml.cs").is_file()


def test_every_v6_page_has_xclass_and_partial_class() -> None:
    bad = []
    for name in v6_pages():
        x = (PAGES / f"{name}.xaml").read_text(encoding="utf-8", errors="ignore")
        cs = (PAGES / f"{name}.xaml.cs").read_text(encoding="utf-8", errors="ignore")
        if f'x:Class="NFStudio.App.Pages.{name}"' not in x:
            bad.append(name + ":x:Class")
        if not re.search(r"partial\s+class\s+" + re.escape(name) + r"\b", cs):
            bad.append(name + ":partial-class")
    assert not bad, "V6 页静态契约不符：" + ", ".join(bad)


def test_every_v6_page_click_handler_resolves() -> None:
    back = (PAGES / "PageBack.g.cs").read_text(encoding="utf-8", errors="ignore")
    bad = []
    for name in v6_pages():
        x = (PAGES / f"{name}.xaml").read_text(encoding="utf-8", errors="ignore")
        body = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in PAGES.glob(f"{name}*.cs")) + "\n" + back
        for m in re.finditer(r'Click="([A-Za-z0-9_]+)"', x):
            if not re.search(r"\b" + re.escape(m.group(1)) + r"\s*\(", body):
                bad.append(name + ":" + m.group(1))
    assert not bad, "Click handler 找不到方法：" + ", ".join(bad[:20])


def test_every_v6_page_has_automation_properties() -> None:
    bad = [name for name in v6_pages() if "AutomationProperties." not in (PAGES / f"{name}.xaml").read_text(encoding="utf-8", errors="ignore")]
    assert not bad, "V6 页没有可访问性名：" + ", ".join(bad)


def test_every_v6_page_uses_the_servicegraph_snapshot() -> None:
    bad = []
    for name in v6_pages():
        cs = (PAGES / f"{name}.xaml.cs").read_text(encoding="utf-8", errors="ignore")
        if "_svc." not in cs:
            bad.append(name)
    assert not bad, "V6 页没有经 ServiceGraph 快照取服务：" + ", ".join(bad)

