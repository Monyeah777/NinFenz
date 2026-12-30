"""V6 50 页逐页「行为锚点」补充断言（在静态契约与 UIA 打开 smoke 之上）。

静态契约（test_windows_v6_pages.py）只验证 x:Class/Click 解析/可访问性/ServiceGraph。
这里补：每页的 Click handler 必须有真实方法体并能进入服务调用；不得是空壳或抛 NotImplemented。
这不是 UIA 实跑（见 UiSmoke），但能挡住“编译过、点下去什么也不做”的页面空壳。
"""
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
    return sorted(p.stem for p in PAGES.glob("*.xaml") if p.stem not in BASELINE_33)


def _handler_body(cs: str, name: str) -> str | None:
    """Naive brace-matching extraction of a handler body from C# code."""
    m = re.search(r"(?:private|public|internal|protected)\s+(?:async\s+)?[\w<>\[\],? ]+\s+" + re.escape(name) + r"\s*\([^)]*\)\s*(\{|=>)", cs)
    if not m:
        return None
    if m.group(1) == "=>":
        end = cs.find(";", m.end())
        return cs[m.end():(end + 1 if end != -1 else len(cs))]
    start = cs.find("{", m.start())
    depth = 0
    for i in range(start, len(cs)):
        ch = cs[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return cs[start + 1:i]
    return None


def test_every_v6_page_has_a_service_behavior_anchor() -> None:
    bad = []
    for name in v6_pages():
        cs = (PAGES / f"{name}.xaml.cs").read_text(encoding="utf-8", errors="ignore")
        if "_svc." not in cs:
            bad.append(name + ":no-svc")
        if "NotImplementedException" in cs:
            bad.append(name + ":notimplemented")
    assert not bad, ", ".join(bad)


def test_every_v6_page_has_at_least_one_click_handler_calling_service() -> None:
    bad = []
    for name in v6_pages():
        x = (PAGES / f"{name}.xaml").read_text(encoding="utf-8", errors="ignore")
        cs = (PAGES / f"{name}.xaml.cs").read_text(encoding="utf-8", errors="ignore")
        handlers = sorted(set(re.findall(r'Click="([A-Za-z0-9_]+)"', x)))
        bodies = [_handler_body(cs, h) for h in handlers]
        if not any(b is not None and "_svc." in b for b in bodies):
            bad.append(name)
    assert not bad, "V6 页面没有任何进入服务层的 Click 行为: " + ", ".join(bad)


def test_no_v6_click_handler_is_an_empty_stub() -> None:
    bad = []
    for name in v6_pages():
        x = (PAGES / f"{name}.xaml").read_text(encoding="utf-8", errors="ignore")
        cs = (PAGES / f"{name}.xaml.cs").read_text(encoding="utf-8", errors="ignore")
        for h in sorted(set(re.findall(r'Click="([A-Za-z0-9_]+)"', x))):
            body = _handler_body(cs, h)
            if body is None:
                continue
            code = "".join(ln.split("//")[0].strip() for ln in body.splitlines())
            if not code.replace(";", "").strip():
                bad.append(name + ":" + h)
    assert not bad, "V6 Click handler 空壳: " + ", ".join(bad)


def test_v6_page_behavior_anchors_cover_all_49() -> None:
    assert len(v6_pages()) == 50


def all_pages() -> list[str]:
    return sorted(p.stem for p in PAGES.glob("*.xaml"))


def test_all_82_pages_have_service_or_servicegraph_anchor() -> None:
    pages = all_pages()
    assert len(pages) == 83
    bad = []
    for name in pages:
        cs = (PAGES / f"{name}.xaml.cs").read_text(encoding="utf-8", errors="ignore")
        if not any(tok in cs for tok in ("_svc.", "AppServices.", "ServiceGraph.")):
            bad.append(name)
    assert not bad, "页面没有服务层行为锚点: " + ", ".join(bad)


def test_every_interactive_page_has_visible_feedback_anchor() -> None:
    # BlocksPage is a tiny read-only summary page (no interactive event); documented exception.
    read_only = {"BlocksPage"}
    bad = []
    for name in all_pages():
        cs = (PAGES / f"{name}.xaml.cs").read_text(encoding="utf-8", errors="ignore")
        if name in read_only:
            continue
        if not re.search(r"StatusText|ErrorText|\.Error|Err\(|catch\(|catch \(", cs):
            bad.append(name)
    assert not bad, "页面没有可见反馈/错误锚点: " + ", ".join(bad)
