using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class SettingsPage : Page
{
    public SettingsPage()
    {
        InitializeComponent();
        VersionText.Text = "Version: " + BuildInfo.Display;
        RefreshCore();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshCore();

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
