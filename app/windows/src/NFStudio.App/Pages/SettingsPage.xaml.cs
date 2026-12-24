using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class SettingsPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public SettingsPage()
    {
        InitializeComponent();
        PageTitleText.Text = PageCopy.SettingsTitle;
        VersionText.Text = "Version: " + BuildInfo.Display;
        ThemeBox.SelectedIndex = NFStudio.App.Core.StyleSettings.Theme switch { "Light" => 1, "Dark" => 2, _ => 0 };
        AiBaseBox.Text = _svc.AiConfig.BaseUrl;
        AiModelBox.Text = _svc.AiConfig.Model;
        AiNetworkToggle.IsOn = _svc.AiConfig.NetworkEnabled;
        AiStatus.Text = "默认离线；API Key 不落盘。";
        AuditSurfaceToggle.IsOn = NFStudio.App.Core.AppSettings.ShowAuditSurface;
        _ = RefreshCoreAsync();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => _ = RefreshCoreAsync();

    private void OnAuditSurface(object sender, RoutedEventArgs e) =>
        NFStudio.App.Core.AppSettings.SetShowAuditSurface(AuditSurfaceToggle.IsOn);

    private void OnApplyAi(object sender, RoutedEventArgs e)
    {
        _svc.AiConfig.BaseUrl = AiBaseBox.Text.Trim();
        _svc.AiConfig.Model = AiModelBox.Text.Trim();
        _svc.AiConfig.ApiKey = AiKeyBox.Password;
        _svc.AiConfig.NetworkEnabled = AiNetworkToggle.IsOn;
        AiStatus.Text = _svc.AiConfig.IsConfigured
            ? "已启用联网；请求只在点击 Generate 时发出。"
            : "未启用联网；保持离线。";
    }

    private void OnOpenFolder(object sender, RoutedEventArgs e)
    {
        var dir = NFStudio.App.Core.HomePaths.DataHome();
        Directory.CreateDirectory(dir);
        System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("explorer.exe", dir) { UseShellExecute = true });
    }

    private void OnTheme(object sender, SelectionChangedEventArgs e)
    {
        var theme = (ThemeBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "System";
        NFStudio.App.Core.StyleSettings.Theme = theme;
        App.ApplyTheme(theme switch
        {
            "Light" => Microsoft.UI.Xaml.ElementTheme.Light,
            "Dark" => Microsoft.UI.Xaml.ElementTheme.Dark,
            _ => Microsoft.UI.Xaml.ElementTheme.Default
        });
    }

    // SR-17/20：等待核心加载改为异步，不再在 UI 线程同步等 Ensure 的 Gate。
    private async Task RefreshCoreAsync()
    {
        if (!await _svc.EnsureAsync())
        {
            CoreText.Text = "Core: " + (_svc.Error ?? "unavailable");
            return;
        }
        var path = Environment.GetEnvironmentVariable("NF_CORE_DLL") ?? "(app dir) nf_app_core.dll";
        CoreText.Text = "Core: " + path + "\nABI: " + _svc.Workbench.Require().AbiVersion;
    }
}
