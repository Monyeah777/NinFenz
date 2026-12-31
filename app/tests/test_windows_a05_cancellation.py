"""A-05：页面 CTS 生命周期 + 长操作取消 + 不阻塞单实例重定向的静态门（不依赖 dotnet/Windows）。"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "app" / "windows" / "src"
APP = SRC / "NFStudio.App"
PAGES = APP / "Pages"
TESTS = ROOT / "app" / "windows" / "tests" / "NFStudio.App.Core.Tests"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_every_page_has_page_scoped_cts_cancelled_on_navigated_from() -> None:
    pages = sorted(PAGES.glob("*.xaml.cs"))
    assert len(pages) == 83, f"page count moved: {len(pages)}"
    for page in pages:
        text = _read(page)
        assert re.search(r"partial class \w+\s*:\s*CancellablePage", text), f"{page.name} not on CancellablePage"
        xaml = _read(page.with_suffix(""))
        assert "<nfpages:CancellablePage" in xaml, f"{page.name} XAML root is not the cancellable page type"
    base = _read(PAGES / "CancellablePage.cs")
    assert "private readonly PageOperationScope _pageOps = new();" in base
    assert "protected override void OnNavigatedTo" in base
    assert "_pageOps.EnsureActive();" in base
    assert "protected override void OnNavigatedFrom" in base
    assert "_pageOps.Cancel();" in base


def test_scope_cancels_and_rearms_with_stale_suppression() -> None:
    scope = _read(SRC / "NFStudio.App.Core" / "PageOperationScope.cs")
    cancel = scope.split("public void Cancel()", 1)[1].split("public bool IsCurrent", 1)[0]
    assert "_epoch++;" in cancel and "retired = _active;" in cancel
    assert cancel.index("_active = null;") < cancel.index("retired.Cancel();") < cancel.index("retired.Dispose();")
    assert "public void EnsureActive()" in scope and "new CancellationTokenSource()" in scope
    assert "public async Task<bool> RunAsync<T>" in scope
    assert "if (!IsCurrent(lease)) return false;" in scope
    assert "catch (OperationCanceledException) when (lease.Token.IsCancellationRequested)" in scope
    assert "apply(result);" in scope


def test_copy_address_replaces_thread_sleep_with_cancellable_async_delay() -> None:
    panels = _read(PAGES / "OrderDetailPage.Panels.cs")
    assert "Thread.Sleep" not in panels
    assert "private async Task CopyAddressAsync()" in panels
    assert "await Task.Delay(120, lease.Token)" in panels
    assert "PageOps.IsCurrent(lease)" in panels
    page = _read(PAGES / "OrderDetailPage.xaml.cs")
    assert re.search(r"private async void OnCopyAddress\(object sender, RoutedEventArgs e\)", page)
    assert 'App.ReportUiException(uiEx, "OnCopyAddress")' in page


def test_cancellable_pages_thread_token_into_long_operations() -> None:
    combo = _read(PAGES / "ComboWorkbenchPage.xaml.cs")
    assert "PageOps.RunAsync(lease" in combo and "svc.Catalog(ct)" in combo
    assert "svc.Catalog(ct), ct" in combo
    wizard = _read(PAGES / "DomainPackWizardPage.xaml.cs")
    assert "PageOps.RunAsync(lease" in wizard and "svc.List(ct)" in wizard
    for name in ("BackupPage.xaml.cs", "BoardPage.xaml.cs", "BatchPage.xaml.cs", "PortablePage.xaml.cs"):
        text = _read(PAGES / name)
        assert "PageOps.RunAsync(lease" in text, f"{name} has no cancellable page operation"
        assert "BackgroundWork.Run(" in text, f"{name} no longer uses BackgroundWork"
    assert "OnNavigatedFrom" in _read(PAGES / "BoardPage.xaml.cs") and "_controller?.Cancel();" in _read(PAGES / "BoardPage.xaml.cs")
    assert "OnNavigatedFrom" in _read(PAGES / "BatchPage.xaml.cs") and "_controller?.Cancel();" in _read(PAGES / "BatchPage.xaml.cs")
    backup = _read(PAGES / "BackupPage.xaml.cs")
    assert "BackupService().Create(HomePaths.DataHome(), ct)" in backup
    assert "BackupService().Restore(file.Path, ct)" in backup


def test_services_propagate_tokens_to_process_runner_and_file_loops() -> None:
    combo = _read(SRC / "NFStudio.App.Core" / "ComboWorkbenchService.cs")
    assert "public CoreResponse Catalog(CancellationToken cancellationToken = default)" in combo
    assert "ProcessRunner.Run(psi, cancellationToken" in combo
    assert "catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)" in combo
    wizard = _read(SRC / "NFStudio.App.Core" / "DomainPackWizardService.cs")
    assert "public CoreResponse List(CancellationToken cancellationToken = default)" in wizard
    assert "ProcessRunner.Run(psi, cancellationToken" in wizard
    backup = _read(SRC / "NFStudio.App.Core" / "BackupService.cs")
    assert "Create(string root, CancellationToken cancellationToken = default)" in backup
    assert "Restore(string zipPath, CancellationToken cancellationToken = default)" in backup
    assert "cancellationToken.ThrowIfCancellationRequested();" in backup
    portable = _read(SRC / "NFStudio.App.Core" / "PortableService.cs")
    for method in ("Export(string root, string zipPath, CancellationToken cancellationToken = default)",
                   "Import(string zipPath, string root, bool overwrite = false, CancellationToken cancellationToken = default)",
                   "Merge(string zipPath, string root, CancellationToken cancellationToken = default)"):
        assert method in portable, f"PortableService missing token on {method}"
    background = _read(SRC / "NFStudio.App.Core" / "BackgroundWork.cs")
    assert "public static Task<T> Run<T>(Func<T> work, CancellationToken cancellationToken)" in background


def test_single_instance_redirect_is_async_and_not_blocking() -> None:
    app = _read(APP / "App.xaml.cs")
    assert "GetAwaiter().GetResult()" not in app
    assert "private async Task RedirectAndExitAsync()" in app
    assert "await target.RedirectActivationToAsync(activation);" in app
    assert "_ = RedirectAndExitAsync();" in app
    assert "if (_redirecting)" in app
    assert "temp = _redirectInstance" not in app
    assert "Environment.Exit(0);" in app


def test_core_tests_cover_stale_continuation_and_token_boundary() -> None:
    program = _read(TESTS / "Program.cs")
    assert "PageOperationScopeTests.Run(Check)" in program
    tests = _read(TESTS / "PageOperationScopeTests.cs")
    assert "stale continuation never touches UI" in tests
    assert "await cancellation is swallowed" in tests
    assert "pre-cancelled background work does not start" in tests
    assert "re-entry re-arms token" in tests
