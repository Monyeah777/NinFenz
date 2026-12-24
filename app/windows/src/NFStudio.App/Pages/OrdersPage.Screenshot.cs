using Microsoft.UI.Xaml;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Sharing;

namespace NFStudio.App.Pages;

/// <summary>
/// UX P2-4 生产单列表的截图模式（partial）：
/// - 列表卡片走 typed OrderListViewModel.SetShareSafe（不复述修订号 / 「查看证据」 / nf:// 地址）；
/// - 「按 nf:// 地址打开」行与「从目标倒推」（V6-06 / nf-md-spec / digest）整块在截图模式隐藏，退出后恢复原展开态；
/// - 状态/无效文件文本仅在展示层经 ShareSafeText 脱敏，VM 原始快照与普通编辑模式不变。
/// </summary>
public sealed partial class OrdersPage
{
    private bool _screenshotHooked;
    private Visibility _fromGoalVisibilityBeforeScreenshot = Visibility.Collapsed;

    private void AttachScreenshotMode()
    {
        if (_screenshotHooked) return;
        _screenshotHooked = true;
        Loaded += OnScreenshotPageLoaded;
        Unloaded += OnScreenshotPageUnloaded;
        ApplyScreenshotChrome();
    }

    private void OnScreenshotPageLoaded(object sender, RoutedEventArgs e)
    {
        AppSettings.Changed -= OnScreenshotSettingsChanged;
        AppSettings.Changed += OnScreenshotSettingsChanged;
        ApplyScreenshotChrome();
    }

    private void OnScreenshotPageUnloaded(object sender, RoutedEventArgs e)
        => AppSettings.Changed -= OnScreenshotSettingsChanged;

    private void OnScreenshotSettingsChanged()
    {
        if (!DispatcherQueue.HasThreadAccess) return;
        ApplyScreenshotChrome();
        if (_listVm is not null) ApplyList();
    }

    /// <summary>隐藏含内部编号/证据的地址行与从目标倒推整块；退出后恢复进入截图模式前的展开状态。</summary>
    private void ApplyScreenshotChrome()
    {
        var on = AppSettings.ScreenshotMode;
        AddressRow.Visibility = on ? Visibility.Collapsed : Visibility.Visible;
        AddressOpenStatusText.Visibility = on ? Visibility.Collapsed : Visibility.Visible;
        FromGoalToggleButton.Visibility = on ? Visibility.Collapsed : Visibility.Visible;
        if (on)
        {
            _fromGoalVisibilityBeforeScreenshot = FromGoalPanel.Visibility;
            FromGoalPanel.Visibility = Visibility.Collapsed;
        }
        else
        {
            FromGoalPanel.Visibility = _fromGoalVisibilityBeforeScreenshot;
        }
    }

    /// <summary>核心未就绪等直接状态提示同样按截图模式脱敏（普通模式原样）。</summary>
    private void ShowStatus(string text)
        => StatusText.Text = AppSettings.ScreenshotMode ? ShareSafeText.Sanitize(text) : text;

    /// <summary>列表展示：切换 typed 卡片的 ShareSafe；状态/无效文件文本只做展示层脱敏（不改 VM 原值）。</summary>
    private void ApplyScreenshotToList(OrderListViewModel vm)
    {
        var on = AppSettings.ScreenshotMode;
        vm.SetShareSafe(on);
        var status = vm.StatusText;
        var invalid = vm.InvalidText;
        StatusText.Text = on ? ShareSafeText.Sanitize(status) : status;
        InvalidText.Text = on ? ShareSafeText.Sanitize(invalid) : invalid;
    }
}

