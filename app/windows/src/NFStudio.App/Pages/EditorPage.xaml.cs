using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class EditorPage : Page
{
    public EditorPage()
    {
        InitializeComponent();
        if (!AppServices.Ensure()) return;
        TitleBox.Text = AppServices.Workbench!.Title;
        TextBox.Text = AppServices.Workbench.Text;
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        var workbench = AppServices.Workbench!;
        workbench.Title = TitleBox.Text;
        workbench.SetText(TextBox.Text);
        var ok = workbench.Build();
        StatusText.Text = ok ? workbench.Message : workbench.Error;
    }
}
