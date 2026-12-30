"""UX P2-4 可分享截图模式静态合同。

Locks the safe UX P2-4 batch:
- a shell HyperlinkButton toggles AppSettings.ScreenshotMode (persisted, default off) and a visible badge;
- while on: version / ABI / expert workbench entry hidden, action status sanitized via ShareSafeText;
- only ScreenshotPolicy.ShareSafePageKeys stay visible; every other page is masked (ContentFrame collapsed);
- Orders list switches its typed view-model to ShareSafe (no revision / evidence action / nf:// address)
  and hides the address row + FromGoal subtree that carry V6-06 / nf-md-spec / digest;
- no new Page, no XAML Button / x:Uid / static-text movement (82 pages / 77 MainWindow buttons intact).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
PAGES = APP / "Pages"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
P = "{http://schemas.microsoft.com/winfx/2006/xaml/presentation}"
X = "{http://schemas.microsoft.com/winfx/2006/xaml}"
INTERNAL = re.compile(r"V6-\d+|nf-[a-z0-9-]+|nf://|digest|schema|sha256", re.I)
VISIBLE = ("Text", "Content", "Header", "PlaceholderText", "ToolTip")


def _read(path: Path) -> str:
    # Bypass the conftest legacy test view (it appends an OnBack marker to Pages/*.cs
    # reads); this gate measures the real source bytes and line count.
    with path.open("r", encoding="utf-8") as handle:
        return handle.read()


def _resw(lang: str) -> dict[str, str]:
    root = ET.parse(APP / "Strings" / lang / "Resources.resw").getroot()
    return {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}


def _by_name(root: ET.Element, name: str) -> ET.Element:
    for el in root.iter():
        if el.get(X + "Name") == name:
            return el
    raise AssertionError("XAML missing x:Name=" + name)


def _policy_pages() -> list[str]:
    src = _read(CORE / "Sharing" / "ScreenshotPolicy.cs")
    block = src.split("ShareSafePageKeys = new[]", 1)[1].split("};", 1)[0]
    return re.findall(r'"([A-Za-z0-9]+Page)"', block)


def test_screenshot_shell_surface_adds_no_page_or_button_baseline() -> None:
    assert len(sorted(PAGES.glob("*.xaml"))) == 83, "Pages count moved"
    root = ET.fromstring(_read(APP / "MainWindow.xaml"))
    assert len(root.findall(f".//{P}Button")) == 77, "MainWindow Button baseline moved"
    link = _by_name(root, "ScreenshotModeLink")
    assert link.tag == P + "HyperlinkButton", "toggle must not be a <Button>"
    assert link.get("Click") == "OnScreenshotModeClick"
    badge = _by_name(root, "ScreenshotModeBadge")
    assert badge.get("Visibility") == "Collapsed"
    assert "截图模式" in (badge.get("Text") or "")
    mask = _by_name(root, "ScreenshotPrivacyMask")
    assert mask.get("Visibility") == "Collapsed"
    assert mask.get("RequestedTheme") == "Dark"
    panel = _by_name(root, "ScreenshotPrivacyPanel")
    assert not list(mask.iter(P + "Button")), "mask must not add a <Button>"
    assert not (panel.get("Text") or "") and not (panel.get("Content") or "")
    for el in mask.iter():
        for key in VISIBLE:
            assert not (el.get(key) or ""), "mask copy is code-built; no XAML static text baseline movement"


def test_screenshot_mode_core_state_and_filter_contract() -> None:
    settings = _read(CORE / "AppSettings.cs")
    for token in (
        "private static bool _screenshotMode;", "public static bool ScreenshotMode",
        "public static void SetScreenshotMode(bool value)", "public static void ToggleScreenshotMode()",
        "_screenshotMode = false;", "_screenshotMode = doc.ScreenshotMode;",
        "ScreenshotMode = _screenshotMode", "public bool ScreenshotMode { get; set; }",
    ):
        assert token in settings, token
    text = _read(CORE / "Sharing" / "ShareSafeText.cs")
    for token in (
        "public static class ShareSafeText", "public static string Sanitize(string? text)",
        "public static bool ContainsInternal(string? text)", "V6-", "nf://", "sha-?256",
        "NF-", "WindowsPath",
    ):
        assert token in text, token
    policy = _read(CORE / "Sharing" / "ScreenshotPolicy.cs")
    for token in (
        "public static class ScreenshotPolicy", "public static bool IsShareSafe(string? pageKey)",
        '"ImportPage"', '"OrdersPage"', '"EditorPage"', '"BlocksPage"',
    ):
        assert token in policy, token
    for p in (CORE / "Sharing" / "ShareSafeText.cs", CORE / "Sharing" / "ScreenshotPolicy.cs"):
        src = _read(p)
        assert "Microsoft.UI" not in src and "Windows." not in src, p.name
        assert "JsonObject" not in src and "JsonNode" not in src and "GetValue<" not in src, p.name
        assert "async void" not in src, p.name
    assert "NFStudio.App.Core.Tests.ScreenshotModeTests.Run(Check);" in _read(TESTS / "Program.cs")
    assert (TESTS / "ScreenshotModeTests.cs").is_file()


def test_screenshot_mode_shell_wiring() -> None:
    shot = _read(APP / "MainWindow.Screenshot.cs")
    for token in (
        "private void OnScreenshotModeClick(", "AppSettings.ToggleScreenshotMode();",
        "AppSettings.SetScreenshotMode(false);", "private void ApplyScreenshotMode()",
        "private void ApplyScreenshotPrivacy(bool on)", "ScreenshotPolicy.IsShareSafe(_currentPageKey)",
        "ContentFrame.Visibility = Visibility.Collapsed;", "ScreenshotPrivacyMask.Visibility = Visibility.Visible;",
        "ScreenshotModeBadge.Visibility", "VersionText.Visibility", "ExpertWorkbenchToggle.Visibility",
        "AppNavigation.ExpertWorkbenchId", "CloseOverlays();", "EnsureScreenshotPrivacyMask();",
    ):
        assert token in shot, token
    cs = _read(APP / "MainWindow.xaml.cs")
    apply_mode = cs.split("private void ApplyMode(string mode)", 1)[1].split("private void ApplyLegacyVisibility()", 1)[0]
    assert "ApplyScreenshotMode();" in apply_mode
    assert "ModeText.Text" not in apply_mode
    assert len(re.findall(r"ModeText\.Text\s*=", cs)) == 1, "ModeText must stay single-writer"
    render = cs.split("private void RenderModeText()", 1)[1].split("private void OnAi(", 1)[0]
    assert "if (!AppSettings.ScreenshotMode)" in render
    assert "_coreAbi" in render
    assert "ApplyScreenshotMode();" in _read(APP / "MainWindow.Navigation.cs")
    ah = _read(APP / "MainWindow.ActionHistory.cs")
    assert "ShareSafeText.Sanitize(status)" in ah
    assert "var shown = AppSettings.ScreenshotMode" in ah


def test_share_safe_page_whitelist_is_statically_clean() -> None:
    keys = _policy_pages()
    assert len(keys) >= 6 and len(set(keys)) == len(keys), keys
    for page in ("ImportPage", "OrdersPage", "EditorPage", "ReaderPage", "OutlinePage", "BlocksPage"):
        assert page in keys, page
    for masked in ("AssemblyViewPage", "OrderDetailPage", "WorkbenchPage", "SettingsPage", "DeliveryPage", "LibraryPage", "ExportPage"):
        assert masked not in keys, "page with local paths/evidence must stay masked: " + masked
    bad: list[str] = []
    for key in keys:
        if key == "OrdersPage":
            continue  # covered by the dedicated hidden-subtree contract below
        xaml = PAGES / (key + ".xaml")
        assert xaml.is_file(), key
        for p in (xaml, PAGES / (key + ".xaml.cs")):
            if not p.is_file():
                continue
            for i, line in enumerate(_read(p).splitlines(), 1):
                if "xmlns" in line:
                    continue
                if INTERNAL.search(line):
                    bad.append(f"{p.name}:{i}")
    assert not bad, "share-safe page shows internal terms outside screenshot hiding: " + " | ".join(bad[:8])


def test_orders_page_hidden_subtrees_cover_its_internal_terms() -> None:
    root = ET.fromstring(_read(PAGES / "OrdersPage.xaml"))
    hidden = {"AddressRow", "FromGoalToggleButton", "FromGoalPanel", "AddressOpenStatusText"}
    for name in hidden:
        _by_name(root, name)

    def strip(node: ET.Element) -> None:
        for child in list(node):
            if child.get(X + "Name") in hidden:
                node.remove(child)
            else:
                strip(child)

    strip(root)
    leftovers: list[str] = []
    for el in root.iter():
        for key, value in el.attrib.items():
            name = key.split("}")[-1]
            if name in VISIBLE or key == "AutomationProperties.Name":
                if INTERNAL.search(value or ""):
                    leftovers.append(f"{key}={value[:80]}")
    assert not leftovers, "visible OrdersPage XAML still exposes internal terms: " + " | ".join(leftovers[:8])
    code = _read(PAGES / "OrdersPage.xaml.cs")
    code_lines = [line.strip() for line in code.splitlines() if INTERNAL.search(line)]
    assert code_lines and all(("FromGoalDigestText" in line or "FromGoalToggleButton" in line) for line in code_lines), code_lines
    assert len(code.splitlines()) <= 150, "OrdersPage.xaml.cs must stay <=150 lines"
    assert "AttachScreenshotMode();" in code
    assert "ApplyScreenshotToList(vm);" in code
    shot = _read(PAGES / "OrdersPage.Screenshot.cs")
    for token in (
        "AddressRow.Visibility", "AddressOpenStatusText.Visibility",
        "FromGoalToggleButton.Visibility", "FromGoalPanel.Visibility",
        "vm.SetShareSafe(on)", "ShareSafeText.Sanitize(status)", "ShareSafeText.Sanitize(invalid)",
        "AppSettings.Changed += OnScreenshotSettingsChanged", "AppSettings.Changed -= OnScreenshotSettingsChanged",
    ):
        assert token in shot, token


def test_orders_typed_view_model_gains_share_safe_derivation() -> None:
    pres = _read(CORE / "Domain" / "Orders" / "OrderListPresentation.cs")
    assert "bool shareSafe = false" in pres
    assert 'shareSafe ? CoreUxText.Get("UxCode_OrderList_Open") : CoreUxText.Get("UxCode_OrderList_ViewEvidence")' in pres
    assert 'shareSafe ? "" : "nf://order/"' in pres
    assert 'row.State == OrderState.Archived ? CoreUxText.Get("UxCode_OrderList_Archived")' in pres
    zh = _resw("zh-CN")
    assert zh.get("UxCode_OrderList_Open") == "打开" and zh.get("UxCode_OrderList_ViewEvidence") == "查看证据"
    assert zh.get("UxCode_OrderList_Archived") == "已归档"
    vm = _read(CORE / "Domain" / "Orders" / "OrderListViewModel.cs")
    assert "public bool ShareSafe { get; private set; }" in vm
    assert "public void SetShareSafe(bool value)" in vm
    assert "OrderListPresentation.Card(row, now, ShareSafe)" in vm
    core_tests = _read(TESTS / "ScreenshotModeTests.cs")
    for token in ("ShareSafeText.Sanitize", "ScreenshotPolicy.IsShareSafe", "AppSettings.SetScreenshotMode", "vm.SetShareSafe(true)"):
        assert token in core_tests, token

