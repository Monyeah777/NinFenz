"""UX P2-2 Inline help / tour replay / changelog static contract.

Locks the safe P2-2 batch:
- a visible shell Help entry (HyperlinkButton, not a <Button>) + F1 opens a code-built Help overlay;
- the Help overlay reuses the existing 3-step Home onboarding through a one-shot in-memory request;
- Home gains a always-visible inline Quick help card built from Core.HelpCenter;
- CHANGELOG.md is copied to the app output, parsed read-only for a preview, with a full-file link;
- no new Page, no XAML Button/x:Uid baseline movement (77 / 82 / 1893 / 1939 untouched).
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
INNER_TERM = re.compile(r"V6-\d+|nf-[a-z0-9-]+|digest|schema|next[-_]action[-_]id", re.I)
CJK = re.compile(r"[\u4e00-\u9fff]")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _resw(lang: str) -> dict[str, str]:
    root = ET.parse(APP / "Strings" / lang / "Resources.resw").getroot()
    return {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}


def _root() -> ET.Element:
    return ET.fromstring(_read(APP / "MainWindow.xaml"))


def _by_name(root: ET.Element, name: str) -> ET.Element:
    for el in root.iter():
        if el.get(X + "Name") == name:
            return el
    raise AssertionError("MainWindow.xaml missing x:Name=" + name)


def test_help_shell_surface_adds_no_page_or_button_baseline() -> None:
    pages = sorted(PAGES.glob("*.xaml"))
    assert len(pages) == 82, f"Pages count moved: {len(pages)}"
    assert not any("help" in p.stem.lower() or "changelog" in p.stem.lower() for p in pages), \
        "Help must reuse the shell overlay, not add a Page"
    root = _root()
    assert len(root.findall(f".//{P}Button")) == 77, "MainWindow Button baseline moved"
    for name in ("HelpLink", "HelpOverlay", "HelpTitle", "HelpIntro", "HelpContent", "HelpCloseLink",
                 "HelpReplayTourLink", "HelpChangelogLink", "HelpStatusText"):
        _by_name(root, name)
    help_link = _by_name(root, "HelpLink")
    assert help_link.tag == P + "HyperlinkButton", "Help entry must not be a <Button>"
    assert help_link.get("Click") == "OnHelpClick"
    overlay = _by_name(root, "HelpOverlay")
    assert overlay.get("Visibility") == "Collapsed"
    assert overlay.get("RequestedTheme") == "Dark"
    assert overlay.get("PreviewKeyDown") == "OnOverlayPreviewKeyDown"
    assert overlay.get("KeyDown") == "OnHelpOverlayKeyDown"
    assert "Key=\"F1\" Invoked=\"OnHelpAccelerator\"" in _read(APP / "MainWindow.xaml")
    for name in ("HelpTitle", "HelpIntro", "HelpCloseLink", "HelpReplayTourLink", "HelpChangelogLink"):
        assert not _by_name(root, name).get("Content") and not _by_name(root, name).get("Text"), \
            f"{name} copy must come from Core so English stays in sync"


def test_help_overlay_is_wired_into_focus_and_esc_teardown() -> None:
    cs = _read(APP / "MainWindow.Help.cs")
    for token in ("private void InitializeHelp()", "private void OnHelpClick(", "private void OnHelpAccelerator(",
                  "private void OpenHelp()", "RememberOverlayOpener();", "CloseNavDrawer();",
                  "BuildHelpOnce();", "HelpOverlay.Visibility = Visibility.Visible;",
                  "HelpCloseLink.Focus(FocusState.Programmatic);", "CloseOverlays(restoreFocus: true);",
                  "private void OnHelpOverlayKeyDown(", "private void OnHelpReplayTourClick(",
                  "HelpCenter.Topics()", "HelpCenter.Shortcuts()",
                  "HelpChangelog.Latest(HelpChangelog.ReadBundled())", "HelpChangelog.Locate()",
                  "Launcher.LaunchUriAsync(new Uri(HelpChangelog.RepositoryUrl))", "HelpCenter.ChangelogMissing()"):
        assert token in cs, token
    nav = _read(APP / "MainWindow.Navigation.cs")
    for method in ("CloseOverlays()", "CloseOverlays(bool restoreFocus)", "RememberOverlayOpener()",
                   "OpenExpertWorkbench()", "OpenGlobalSearch()"):
        body = nav.split("private void " + method, 1)[1].split("}", 1)[0]
        assert "HelpOverlay" in body, f"{method} must hide/account for the Help overlay"
    resp = _read(APP / "MainWindow.Responsive.cs")
    assert "HelpOverlay.Visibility == Visibility.Visible" in resp, "root Esc must close Help overlay"
    undo = _read(APP / "MainWindow.ActionHistory.cs")
    blocked = undo.split("private bool IsShellHistoryShortcutBlocked()", 1)[1].split(";", 1)[0]
    assert "HelpOverlay.Visibility == Visibility.Visible" in blocked, "Ctrl+Z must not act behind the Help overlay"
    assert "InitializeHelp();" in _read(APP / "MainWindow.xaml.cs")


def test_replay_reuses_existing_three_step_onboarding_from_home() -> None:
    cs = _read(APP / "MainWindow.Help.cs")
    assert "HomeTourReplay.Request();" in cs
    assert "ContentFrame.Navigate(typeof(Pages.ImportPage), _svc);" in cs
    home = _read(PAGES / "ImportPage.Home.cs")
    for token in ("HomeTourReplay.Consume()", "_tourReplay = true;", "_tour.Restart();", "RenderTour();",
                  "HomeOnboardingProgress _tour = new();", "AppSettings.HomeOnboardingDone",
                  "AppSettings.CompleteHomeOnboarding();"):
        assert token in home, token
    replay = _read(CORE / "Home" / "HomeTourReplay.cs")
    for token in ("public static class HomeTourReplay", "public static void Request()",
                  "public static bool Consume()", "public static bool Pending"):
        assert token in replay, token
    assert "Microsoft.UI" not in replay and "Windows." not in replay
    assert "File." not in replay and "Directory." not in replay, "replay request is in-memory only"
    assert "NFStudio.App.Core.Tests.HelpUxTests.Run(Check);" in _read(TESTS / "Program.cs")
    assert (TESTS / "HelpUxTests.cs").is_file()


def test_home_quick_help_is_discoverable_under_expander_and_copy_is_single_source() -> None:
    home = _read(PAGES / "ImportPage.Home.cs")
    assert "moreBody.Children.Add(BuildHelpCard());" in home
    assert "Header = HomeCopy.MoreHelpAndSample()," in home
    assert "private Border BuildHelpCard()" in home
    for token in ("HelpCenter.InlineTitle()", "HelpCenter.InlineIntro()", "HelpCenter.InlineTips()",
                  "HelpCenter.InlineFooter()", "BuildHelpCard"):
        assert token in home, token
    center = _read(CORE / "Help" / "HelpCenter.cs")
    trans = _read(CORE / "Help" / "HelpTranslations.cs")
    for token in ("public sealed record HelpTopic", "public sealed record HelpShortcut",
                  "public static IReadOnlyList<HelpTopic> Topics()", "public static IReadOnlyList<HelpShortcut> Shortcuts()",
                  "public static IReadOnlyList<string> InlineTips()", "public static class HelpCenter",
                  "Localization.IsEnglish", "HelpTranslations.TryGet"):
        assert token in center, token
    assert not INNER_TERM.search(center), "help copy must not show internal terms"
    used = set(re.findall(r'\bT\("([^"]+)"', center))
    offered = set(re.findall(r'\["([^"]+)"\]\s*=', trans))
    missing = sorted(k for k in used if k not in offered)
    assert not missing, f"help copy keys missing English translations: {missing}"
    assert len(used) >= 30, f"help copy keys too few: {len(used)}"
    values = re.findall(r'\["(help\.[^"]+)"\]\s*=\s*"((?:[^"\\]|\\.)*)"', trans)
    assert len(values) == len(offered), "HelpTranslations values parse"
    bad = [k for k, v in values if CJK.search(v)]
    assert not bad, f"English help copy still has CJK: {bad[:5]}"
    for key in ("help.topic1_title", "help.topic2_body", "help.key_help", "help.tip1"):
        assert key in offered
    zh_help = _resw("zh-CN")
    assert "重看 3 步导览" in zh_help["help.tour_replay"] and "更新日志" in zh_help["help.changelog_heading"]
    assert "重看 3 步导览" in zh_help["home.tour_replay"]


def test_changelog_is_shipped_parsed_read_only_and_linked() -> None:
    changelog = ROOT / "CHANGELOG.md"
    assert changelog.is_file()
    text = _read(changelog)
    assert re.search(r"^## ", text, re.M), "CHANGELOG.md must have an H2 section for the preview"
    csproj = _read(APP / "NFStudio.App.csproj")
    assert "CHANGELOG.md" in csproj and "CopyToOutputDirectory=\"PreserveNewest\"" in csproj
    assert "../../../../CHANGELOG.md" in csproj, "Content must point at the repo-root changelog"
    parser = _read(CORE / "Help" / "HelpChangelog.cs")
    for token in ("public static class HelpChangelog", "public sealed record HelpRelease",
                  "public static string? Locate(", "public static string? ReadBundled(",
                  "public static HelpRelease? Latest(", "public static string StripMarkdown(",
                  "public const string FileName = \"CHANGELOG.md\";",
                  "https://github.com/Monyeah777/NinFenz/blob/main/CHANGELOG.md",
                  "File.ReadAllText(path)", "line.StartsWith(\"## \", StringComparison.Ordinal)",
                  "line.StartsWith(\"- \", StringComparison.Ordinal)"):
        assert token in parser, token
    assert "Microsoft.UI" not in parser and "Windows." not in parser
    assert "File.Write" not in parser and "File.Append" not in parser and "File.Delete" not in parser, \
        "changelog reader must stay read-only"
    cs = _read(APP / "MainWindow.Help.cs")
    for token in ("HelpCenter.ChangelogHeading()", "HelpCenter.ChangelogLinkText()",
                  "HelpCenter.ChangelogSource()", "HelpCenter.ChangelogLinkFailed()", "TryOpenWithShell(path)"):
        assert token in cs, token
    assert 'name="help_changelog' not in _read(APP / "Strings" / "zh-CN" / "Resources.resw"), \
        "no page-namespace resw keys were added"


def test_no_new_stable_gate_counters_were_touched_by_p2_help() -> None:
    xaml = _read(APP / "MainWindow.xaml")
    assert xaml.count("<HyperlinkButton") >= 3
    # Help overlay content is code-built; no <Button>/x:Uid was added to Pages by this batch.
    home = _read(PAGES / "ImportPage.xaml")
    assert home.count("x:Uid=") == 6
    assert len(re.findall(r"<Button\b", home)) == 3
    # the Core pure-logic file must stay free of WinUI / JSON helper ratchet smells
    for p in (CORE / "Help" / "HelpCenter.cs", CORE / "Help" / "HelpTranslations.cs", CORE / "Help" / "HelpChangelog.cs"):
        src = _read(p)
        assert "Microsoft.UI" not in src and "Windows." not in src, p.name
        assert "JsonObject" not in src and "JsonNode" not in src and "GetValue<" not in src, p.name
        assert "async void" not in src and "!." not in src, p.name
