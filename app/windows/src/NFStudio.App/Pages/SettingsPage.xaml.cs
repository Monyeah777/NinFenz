using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class SettingsPage : Page
{
    public SettingsPage()
    {
        InitializeComponent();
        VersionText.Text = "Version: " + BuildInfo.Display;
        ThemeBox.SelectedIndex = NFStudio.App.Core.StyleSettings.Theme switch { "Light" => 1, "Dark" => 2, _ => 0 };
        AiBaseBox.Text = AppServices.AiConfig.BaseUrl;
        AiModelBox.Text = AppServices.AiConfig.Model;
        AiNetworkToggle.IsOn = AppServices.AiConfig.NetworkEnabled;
        AiStatus.Text = "默认离线；API Key 不落盘。";
        AuditSurfaceToggle.IsOn = NFStudio.App.Core.AppSettings.ShowAuditSurface;
        RefreshCore();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshCore();

    private void OnAuditSurface(object sender, RoutedEventArgs e) =>
        NFStudio.App.Core.AppSettings.SetShowAuditSurface(AuditSurfaceToggle.IsOn);

    private void OnApplyAi(object sender, RoutedEventArgs e)
    {
        AppServices.AiConfig.BaseUrl = AiBaseBox.Text.Trim();
        AppServices.AiConfig.Model = AiModelBox.Text.Trim();
        AppServices.AiConfig.ApiKey = AiKeyBox.Password;
        AppServices.AiConfig.NetworkEnabled = AiNetworkToggle.IsOn;
        AiStatus.Text = AppServices.AiConfig.IsConfigured
            ? "已启用联网；请求只在点击 Generate 时发出。"
            : "未启用联网；保持离线。";
    }

    private void OnOpenFolder(object sender, RoutedEventArgs e)
    {
        var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var dir = Path.Combine(home, "NFStudio");
        Directory.CreateDirectory(dir);
        System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("explorer.exe", dir) { UseShellExecute = true });
    }

    private void OnTheme(object sender, SelectionChangedEventArgs e)
    {
        var theme = (ThemeBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "System";
        NFStudio.App.Core.StyleSettings.Theme = theme;
        if (App.MainWindow?.Content is Microsoft.UI.Xaml.FrameworkElement root)
            root.RequestedTheme = theme switch
            {
                "Light" => Microsoft.UI.Xaml.ElementTheme.Light,
                "Dark" => Microsoft.UI.Xaml.ElementTheme.Dark,
                _ => Microsoft.UI.Xaml.ElementTheme.Default
            };
    }

    private void RefreshCore()
    {
        if (!AppServices.Ensure())
        {
            CoreText.Text = "Core: " + (AppServices.Error ?? "unavailable");
            return;
        }
        var path = Environment.GetEnvironmentVariable("NF_CORE_DLL") ?? "(app dir) nf_app_core.dll";
        CoreText.Text = "Core: " + path + "\nABI: " + AppServices.Workbench!.AbiVersion;
    }
}
