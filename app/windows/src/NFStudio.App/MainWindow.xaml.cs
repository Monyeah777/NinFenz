using Microsoft.UI.Xaml;

namespace NFStudio.App;

public sealed partial class MainWindow : Window
{
    public MainWindow()
    {
        InitializeComponent();
        VersionText.Text = BuildInfo.Display;
        RouteText.Text = "Home · " + NFStudio.App.Core.StudioRoutes.Home.Title;
    }
}
