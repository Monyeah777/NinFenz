"""UX P1-1 Home + first-run 3-step onboarding + trial sample static contract.

Locks the Home area that lives inside ImportPage (no new Page -> 82-page baseline untouched):
- Home content is code-built into HomeRoot; ImportPage.xaml keeps its 6 x:Uid / 3 Button / 7 static text props;
- first-run tour is 3 steps and completed once through AppSettings.HomeOnboardingDone;
- trial sample lives in the temp area (never inside the data root), is labelled and clearable;
- Home/tour/sample copy comes from Core (HomeCopy) and has no internal jargon.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
CORE = ROOT / "app" / "windows" / "src" / "NFStudio.App.Core"
PAGES = APP / "Pages"
HOME_CORE = CORE / "Home"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"
INNER_TERM = re.compile(r"V6-\d+|nf-[a-z0-9-]+|digest|schema|next[-_]action[-_]id", re.I)


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _resw(lang: str) -> dict[str, str]:
    root = ET.parse(APP / "Strings" / lang / "Resources.resw").getroot()
    return {d.attrib["name"]: (d.findtext("value") or "") for d in root.findall("data")}


def test_home_area_lives_in_importpage_without_new_page_or_control_baseline() -> None:
    pages = sorted(PAGES.glob("*.xaml"))
    assert len(pages) == 82, f"Pages count moved: {len(pages)}"
    xaml = _read(PAGES / "ImportPage.xaml")
    for name in ("HomeRoot", "ImportSection", "PageTitleText", "PathBox", "StatusText", "ImportHintText"):
        assert f'x:Name="{name}"' in xaml, name
    assert xaml.count("x:Uid=") == 6, "ImportPage x:Uid count must stay 6"
    assert len(re.findall(r"<Button\b", xaml)) == 3, "ImportPage XAML button count must stay 3"
    assert "TitleTextBlockStyle" in xaml, "PageHeader H1 stays in XAML for the design gate"
    assert (PAGES / "ImportPage.Home.cs").is_file()
    home_cs = _read(PAGES / "ImportPage.Home.cs")
    for token in ("BuildHome()", "HomeRoot.Children.Add", "BuildHeroCard", "BuildQueueCard", "BuildSampleCard", "RenderTour"):
        assert token in home_cs, token
    # The home entry still lands on ImportPage (shell contract), not a new Page/route.
    nav = _read(CORE / "AppNavigation.cs")
    assert 'new("home", "UxCode_Nav_Title_home", "Home"' in nav and '"ImportPage"' in nav.split('new("home"', 1)[1].split(")", 1)[0]
    assert _resw("zh-CN").get("UxCode_Nav_Title_home") == "主页"
    assert "typeof(ImportPage)" in _read(APP / "MainWindow.xaml.cs")


def test_home_copy_is_single_source_without_internal_terms() -> None:
    copy = _read(HOME_CORE / "HomeCopy.cs")
    translations = _read(HOME_CORE / "HomeTranslations.cs")
    assert not INNER_TERM.search(copy), "HomeCopy must not show V6/nf-/digest/schema terms"
    assert not INNER_TERM.search(translations), "Home English copy must not show internal terms"
    used = set(re.findall(r'\bT\("([^"]+)"', copy))
    assert len(used) >= 55, f"home copy keys too few: {len(used)}"
    offered = set(re.findall(r'\["([^"]+)"\]\s*=', translations))
    missing = sorted(k for k in used if k not in offered)
    assert not missing, f"home copy keys missing English translations: {missing}"
    # English words exist for key surfaces (not only the zh baseline).
    for key, word in (("home.title", "Home"), ("home.tour_step1_title", "production order"), ("home.sample_button", "trial sample")):
        assert f'["{key}"]' in translations and word in translations, (key, word)


def test_onboarding_is_three_steps_and_completed_once_via_settings() -> None:
    tour = _read(HOME_CORE / "HomeOnboarding.cs")
    assert "StepCount = 3" in tour
    assert "public bool Next()" in tour and "public bool Back()" in tour and "Restart()" in tour
    settings = _read(CORE / "AppSettings.cs")
    for token in ("HomeOnboardingDone", "CompleteHomeOnboarding()", "public bool HomeOnboardingDone", "_homeOnboardingDone = doc.HomeOnboardingDone"):
        assert token in settings, token
    assert "HomeOnboardingDone = _homeOnboardingDone" in settings, "settings.Save must persist onboarding flag"
    home_cs = _read(PAGES / "ImportPage.Home.cs")
    assert "AppSettings.HomeOnboardingDone" in home_cs
    assert "AppSettings.CompleteHomeOnboarding();" in home_cs
    assert "if (_tour.IsLastStep) FinishTour(false);" in home_cs
    assert "skip.Click += (_, _) => FinishTour(true);" in home_cs
    # The onboarding is rendered from a 3-step state machine, not ad-hoc counters.
    assert "_tour.Current" in home_cs and "HomeOnboardingProgress" in home_cs
    for i in (1, 2, 3):
        assert f"home.tour_step{i}_title" in _read(HOME_CORE / "HomeCopy.cs")
    assert "HomeUxTests.Run(Check);" in _read(TESTS / "Program.cs")
    assert (TESTS / "HomeUxTests.cs").is_file()


def test_trial_sample_is_sandboxed_labelled_and_clearable() -> None:
    sample = _read(HOME_CORE / "HomeSampleArea.cs")
    assert "Path.GetTempPath()" in sample and "NFSTUDIO-SAMPLE.txt" in sample and "sample.md" in sample
    assert "DataRootPath.IsInside" in sample, "sample area must refuse overlap with the real data root"
    assert "HomePaths.Resolve().Root" in sample, "must resolve the data root without creating it"
    assert "orders" not in sample, "sample area must never touch orders/"
    assert "public string Ensure()" in sample and "public bool Clear()" in sample and "HomeCopy.SampleMarker()" in sample
    assert "File.Delete(MarkerPath)" in sample and "File.Delete(SamplePath)" in sample
    home_cs = _read(PAGES / "ImportPage.Home.cs")
    for token in ("HomeSampleArea", "SampleCreate()", "SampleClear()", "OnHomeClearSample", "HomeCopy.SampleCleared()"):
        assert token in home_cs, token
    # The legacy OnSample button no longer writes sample.md next to the exe.
    code = _read(PAGES / "ImportPage.xaml.cs")
    assert "AppContext.BaseDirectory" not in code
    assert "CreateTrialSample()" in code and "workbench.Import(sample)" in code
    assert "Path.Combine(AppContext.BaseDirectory, \"sample.md\")" not in code
    # Labelling is in the sample itself and its marker.
    copy = _read(HOME_CORE / "HomeCopy.cs")
    zh_home = "\n".join(_resw("zh-CN").values())
    assert "不是真实数据" in zh_home and "试用样例" in zh_home
    assert "CoreUxText.Get(key)" in copy
    assert "SampleHint()" in home_cs and "SamplePath(" in home_cs


def test_home_queue_reuses_order_list_presentation_and_never_writes() -> None:
    queue = _read(HOME_CORE / "HomeQueue.cs")
    assert "OrderListPresentation.Card(row, at)" in queue
    assert "OrderListStatus.Closed or OrderListStatus.Archived" in queue
    assert "DefaultTake = 3" in queue
    assert "File." not in queue and "Directory." not in queue, "home queue must be read-only"
    home_cs = _read(PAGES / "ImportPage.Home.cs")
    assert "orders.ListOrders()" in home_cs
    assert "Frame.Navigate(typeof(OrderDetailPage), path)" in home_cs
    assert "Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current)" in home_cs
    # The three Home actions required by the UX review exist.
    for token in ("ActionNew()", "ActionContinueDetail(title)", "ActionImport()", "BuildRecentCard()"):
        assert token in home_cs, token
