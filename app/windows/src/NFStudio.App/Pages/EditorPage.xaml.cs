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

    private void OnReplace(object sender, RoutedEventArgs e)
    {
        var find = FindBox.Text;
        if (find.Length == 0) { StatusText.Text = "查找串为空"; return; }
        var next = TextBox.Text;
        var count = next.Split(find, StringSplitOptions.None).Length - 1;
        TextBox.Text = next.Replace(find, ReplaceBox.Text, StringComparison.Ordinal);
        StatusText.Text = "已替换 " + count + " 处";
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
