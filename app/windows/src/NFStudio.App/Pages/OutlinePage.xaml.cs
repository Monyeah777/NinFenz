using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class OutlinePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly OutlineService _service = new();

    public OutlinePage()
    {
        InitializeComponent();
        Refresh();
    }

    private void Refresh()
    {
        var markdown = _svc.Ensure() ? _svc.Workbench.Require().Markdown : "";
        var headings = _service.Headings(markdown);
        OutlineList.Items.Clear();
        foreach (var heading in headings) OutlineList.Items.Add(heading);
        StatusText.Text = headings.Count == 0 ? "先装配，再查看大纲。" : headings.Count + " 个标题";
        var stats = new OutlineAnalyzer().Analyze(markdown, _service);
        StatsText.Text = $"总字数 {stats.Words} · 章节 {stats.Sections} · 最短/最长 {stats.Shortest}/{stats.Longest} · 平衡 {stats.Balance:0.00}";
    }

    private void Apply(Func<string, string> action)
    {
        if (!_svc.Ensure()) return;
        var workbench = _svc.Workbench!;
        workbench.SetMarkdown(action(workbench.Markdown));
        Refresh();
        StatusText.Text = "大纲已更新；再次装配会按草稿重算。";
    }

    private void OnReorder(object sender, DragItemsCompletedEventArgs e)
    {
        var order = OutlineList.Items.Select(i => i?.ToString() ?? "").ToList();
        Apply(md => _service.Reorder(md, order));
    }

    private void OnSolve(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var sections = int.TryParse(TargetSectionsBox.Text, out var s) ? s : 6;
        var words = int.TryParse(TargetWordsBox.Text, out var w) ? w : 6000;
        var plan = new OutlineSolver().Solve(_svc.Workbench.Require().Markdown, sections, words);
        AnalysisText.Text = plan.Rationale + "\n预算：" + string.Join(" / ", plan.Budgets);
    }

    private void OnAnalyze(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var rhythm = new OutlineSolver().Rhythm(_svc.Workbench.Require().Markdown);
        var edges = new OutlineSolver().Graph(_svc.Workbench.Require().Markdown);
        AnalysisText.Text = $"节奏评分 {rhythm.Score} · {string.Join("；", rhythm.Reasons)}\n论证边 {edges.Count}（顺序）";
    }

    private void OnGenerate(object sender, RoutedEventArgs e)
    {
        var template = (TemplateBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "plain";
        Apply(md => new OutlineAnalyzer().AddGenerated(md, TitleBox.Text, MaterialBox.Text, template));
    }

    private void OnAdd(object sender, RoutedEventArgs e) => Apply(md => _service.AddSection(md, TitleBox.Text));
    private void OnDelete(object sender, RoutedEventArgs e) => Apply(md => _service.DeleteSection(md, OutlineList.SelectedIndex));
    private void OnUp(object sender, RoutedEventArgs e) => Apply(md => _service.MoveSection(md, OutlineList.SelectedIndex, -1));
    private void OnDown(object sender, RoutedEventArgs e) => Apply(md => _service.MoveSection(md, OutlineList.SelectedIndex, 1));
    private void OnMerge(object sender, RoutedEventArgs e) => Apply(md => _service.MergeWithNext(md, OutlineList.SelectedIndex));
}
