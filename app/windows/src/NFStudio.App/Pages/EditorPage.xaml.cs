using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;

namespace NFStudio.App.Pages;

public sealed partial class EditorPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public EditorPage()
    {
        InitializeComponent();
        GoToExport.Content = UxText.Get("UxCode_Studio_ExportLink");
        GoToExport.Click += (_, _) => Frame.Navigate(typeof(ExportPage), _svc);
        if (!_svc.Ensure()) return;
        var workbench = _svc.Workbench.Require();
        TitleBox.Text = workbench.Title;
        TextBox.Text = workbench.Text;
        TitleBox.TextChanged += (_, _) => workbench.Title = TitleBox.Text;
        TextBox.TextChanged += (_, _) => workbench.SetText(TextBox.Text);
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
        StatusText.Text = UxText.Format("UxCode_Editor_MatchCountFormat", MatchList.Items.Count);
    }

    private void OnReplaceSelected(object sender, RoutedEventArgs e)
    {
        if (MatchList.SelectedIndex < 0) { StatusText.Text = UxText.Get("UxCode_Editor_SelectMatchFirst"); return; }
        var line = MatchList.SelectedIndex;
        if (MatchList.SelectedItem?.ToString() is not { } selected) return;
        var targetLine = int.Parse(selected.Split(':')[0]);
        TextBox.Text = new NFStudio.App.Core.FindReplaceService().ReplaceAt(TextBox.Text, targetLine, CurrentOptions(), ReplaceBox.Text);
        MatchList.Items.RemoveAt(line);
        StatusText.Text = UxText.Format("UxCode_Editor_ReplacedLineFormat", targetLine);
    }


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
        StatusText.Text = UxText.Format("UxCode_Editor_ReplacedCountFormat", count, FindBox.Text);
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var workbench = _svc.Workbench!;
        workbench.Title = TitleBox.Text;
        workbench.SetText(TextBox.Text);
        var ok = workbench.Build();
        StatusText.Text = ok ? workbench.Message : workbench.Error;
    }
}
