using Microsoft.UI.Xaml;
using NFStudio.App.Core;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;

namespace NFStudio.App.Pages;

public sealed partial class EditorPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly FindReplaceService _find = new();
    private FindReplaceService.PreviewPlan? _preview;

    private void InvalidatePreview()
    {
        if (_preview is null) return;
        MatchList.ItemsSource = null;
        _preview = null;
        StatusText.Text = UxText.Get("UxCode_Studio_Recheck");
    }

    public EditorPage()
    {
        InitializeComponent();
        MatchList.SelectionChanged += (_, _) =>
        {
            if (_preview != null && MatchList.SelectedItem is FindReplaceService.Edit hit && _preview.Text == TextBox.Text)
                TextBox.Select(hit.Start, hit.Before.Length);
        };
        GoToExport.Content = UxText.Get("UxCode_Studio_ExportLink");
        GoToExport.Click += (_, _) => Frame.Navigate(typeof(ExportPage), _svc);
        if (!_svc.Ensure()) return;
        var workbench = _svc.Workbench.Require();
        TitleBox.Text = workbench.Title;
        TextBox.Text = workbench.Text;
        TitleBox.TextChanged += (_, _) => workbench.Title = TitleBox.Text;
        TextBox.TextChanged += (_, _) => { workbench.SetText(TextBox.Text); InvalidatePreview(); };
        FindBox.TextChanged += (_, _) => InvalidatePreview();
        ReplaceBox.TextChanged += (_, _) => InvalidatePreview();
        HeadingBox.SelectionChanged += (_, _) => InvalidatePreview();
        RegexBox.Checked += (_, _) => InvalidatePreview();
        RegexBox.Unchecked += (_, _) => InvalidatePreview();
        FindBox.KeyDown += (_, e) =>
        {
            if (e.Key != Windows.System.VirtualKey.Enter) return;
            e.Handled = true;
            OnPreview(this, e);
        };
        var shortcut = new KeyboardAccelerator { Key = Windows.System.VirtualKey.F, Modifiers = Windows.System.VirtualKeyModifiers.Control };
        shortcut.Invoked += (_, e) => { FindBox.Focus(FocusState.Keyboard); FindBox.SelectAll(); e.Handled = true; };
        KeyboardAccelerators.Add(shortcut);
    }

    private NFStudio.App.Core.FindOptions CurrentOptions()
    {
        var options = _find.ParseQuery(FindBox.Text);
        if (HeadingBox.SelectedIndex > 0) options = options with { HeadingLevel = HeadingBox.SelectedIndex };
        if (RegexBox.IsChecked == true) options = options with { UseRegex = true };
        return options;
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        _preview = _find.Prepare(TextBox.Text, CurrentOptions(), ReplaceBox.Text);
        MatchList.ItemsSource = _preview.Edits;
        StatusText.Text = _preview.Error ?? UxText.Format("UxCode_Editor_MatchCountFormat", _preview.Edits.Count);
    }

    private void OnReplaceSelected(object sender, RoutedEventArgs e)
    {
        if (_preview is null || MatchList.SelectedItems.Count == 0)
        { StatusText.Text = UxText.Get("UxCode_Editor_SelectMatchFirst"); return; }
        var edits = MatchList.SelectedItems.Cast<FindReplaceService.Edit>().OrderBy(x => x.Start).ToArray();
        var selected = _preview with { Edits = edits };
        var next = selected.Apply(TextBox.Text, CurrentOptions(), ReplaceBox.Text);
        if (next == TextBox.Text) { InvalidatePreview(); return; }
        TextBox.Text = next;
        InvalidatePreview();
        TextBox.Focus(FocusState.Programmatic);
        TextBox.Select(edits[0].Start, edits[0].After.Length);
        StatusText.Text = edits.Length == 1 ? UxText.Format("UxCode_Editor_ReplacedLineFormat", edits[0].Index + 1)
            : UxText.Format("UxCode_Editor_ReplacedCountFormat", edits.Count(x => x.Before != x.After), FindBox.Text);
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
        var options = CurrentOptions();
        var plan = _find.Prepare(TextBox.Text, options, ReplaceBox.Text);
        if (plan.Error is not null) { StatusText.Text = plan.Error; return; }
        var next = plan.Apply(TextBox.Text, options, ReplaceBox.Text);
        if (next != TextBox.Text) TextBox.Text = next;
        InvalidatePreview();
        StatusText.Text = UxText.Format("UxCode_Editor_ReplacedCountFormat", plan.Edits.Count(edit => edit.Before != edit.After), FindBox.Text);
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
