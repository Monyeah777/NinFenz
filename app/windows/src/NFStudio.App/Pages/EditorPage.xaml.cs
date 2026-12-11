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

    private NFStudio.App.Core.FindOptions CurrentOptions()
    {
        var service = new NFStudio.App.Core.FindReplaceService();
        var options = service.ParseQuery(FindBox.Text);
        if (HeadingBox.SelectedIndex > 0) options = options with { HeadingLevel = HeadingBox.SelectedIndex };
        if (RegexBox.IsChecked == true) options = options with { UseRegex = true };
        return options;
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        var service = new NFStudio.App.Core.FindReplaceService();
        MatchList.Items.Clear();
        foreach (var match in service.Preview(TextBox.Text, CurrentOptions(), ReplaceBox.Text))
            MatchList.Items.Add(match.LineIndex + ": " + match.Replaced);
        StatusText.Text = MatchList.Items.Count + " 行匹配";
    }

    private void OnReplaceSelected(object sender, RoutedEventArgs e)
    {
        if (MatchList.SelectedIndex < 0) { StatusText.Text = "先选一条匹配"; return; }
        var line = MatchList.SelectedIndex;
        var targetLine = int.Parse(MatchList.SelectedItem.ToString()!.Split(':')[0]);
        TextBox.Text = new NFStudio.App.Core.FindReplaceService().ReplaceAt(TextBox.Text, targetLine, CurrentOptions(), ReplaceBox.Text);
        MatchList.Items.RemoveAt(line);
        StatusText.Text = "已替换第 " + targetLine + " 行";
    }

    private void OnA200(object sender, RoutedEventArgs e) => TextBox.FontSize = TextBox.FontSize >= 32 ? 16 : 32;

    private void OnRtl(object sender, RoutedEventArgs e) => TextBox.FlowDirection = TextBox.FlowDirection == FlowDirection.RightToLeft ? FlowDirection.LeftToRight : FlowDirection.RightToLeft;

    private void InsertBlock(string kind)
    {
        TextBox.Text = new NFStudio.App.Core.MarkdownBlocks().Insert(TextBox.Text, kind);
    }

    private void OnH1(object sender, RoutedEventArgs e) => InsertBlock("h1");
    private void OnH2(object sender, RoutedEventArgs e) => InsertBlock("h2");
    private void OnList(object sender, RoutedEventArgs e) => InsertBlock("list");
    private void OnQuote(object sender, RoutedEventArgs e) => InsertBlock("quote");
    private void OnCode(object sender, RoutedEventArgs e) => InsertBlock("code");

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
