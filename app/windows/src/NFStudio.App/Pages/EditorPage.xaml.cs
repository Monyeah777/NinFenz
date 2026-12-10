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
        var service = new NFStudio.App.Core.FindReplaceService();
        var options = service.ParseQuery(FindBox.Text);
        if (HeadingBox.SelectedIndex > 0) options = options with { HeadingLevel = HeadingBox.SelectedIndex };
        if (RegexBox.IsChecked == true) options = options with { UseRegex = true };
        var count = service.Matches(TextBox.Text, options).Count;
        TextBox.Text = service.Replace(TextBox.Text, options, ReplaceBox.Text);
        StatusText.Text = "已替换 " + count + " 行（查询：" + FindBox.Text + "）";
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
