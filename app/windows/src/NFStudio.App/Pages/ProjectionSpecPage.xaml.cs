using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.ProjectionSpec;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-35 形态投影声明 Studio 页（静态面）：经 ProjectionSpecService 调同一 core op
/// projection-spec-list/show/validate/preview/apply。
/// 声明（nf-projection-spec/1）是可编辑纯数据：source_kind→form/unit/path/template/order/limit；
/// 校验错误逐条 code/path/message/fix 文字化；预览只读零写盘（placements/rendered/render_digest/graph_digest/preview_digest）；
/// 应用需勾选确认，经 V6-30 projection-create 真实生成 graph（改声明 → 新 spec_digest → 新派生 graph id，旧 graph 不重写）。
/// 键盘：列表回车加载；AccessKey；读屏：AutomationProperties.Name + LiveSetting；状态文字化不只颜色。
/// 不写死 longform/cards/qa：目标 form 来自 V6-29 注册表（含域包新 form）；不 eval 任何模板/表达式。
/// A-02：JSON 读面与大段展示文案已移到 Domain/ProjectionSpec 的 typed view / parser / text / view model；
/// 页面只留 UI、XAML 事件与服务调用。
/// 本机 WinUI 构建/UI smoke 未实跑，方案 §10 如实登记。
/// </summary>
public sealed partial class ProjectionSpecPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly ProjectionSpecPageViewModel _vm = new();

    public ProjectionSpecPage()
    {
        InitializeComponent();
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        IssueList.Items.Clear();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_ProjectionSpec_RootTextFormat",
            _svc.ProjectionSpecs?.Root ?? UxText.Get("UxCode_ProjectionSpec_RootNotInitialized"));
        RefreshAll();
    }

    private void ShowIssues(IReadOnlyList<ProjectionSpecIssueView>? issues)
    {
        IssueList.Items.Clear();
        if (issues is null) return;
        foreach (var it in issues) IssueList.Items.Add(ProjectionSpecPageText.IssueLine(it));
    }

    private void ShowPlacements(IReadOnlyList<ProjectionSpecPlacementView> rows)
    {
        PlacementList.Items.Clear();
        foreach (var p in rows) PlacementList.Items.Add(ProjectionSpecPageText.PlacementLine(p));
    }

    private void RefreshAll()
    {
        if (_svc.ProjectionSpecs is null)
        {
            StatusText.Text = UxText.Format("UxCode_ProjectionSpec_ServiceNotReadyFormat",
                _svc.Error ?? UxText.Get("UxCode_ProjectionSpec_RetryLater"));
            return;
        }
        _vm.BeginRefresh();
        ClearErrors();
        SpecList.Items.Clear();
        var res = _svc.ProjectionSpecs.SpecList();
        var list = ProjectionSpecViewParser.Listing(res);
        if (list is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_ProjectionSpec_ListFailed");
            _vm.EndRefresh();
            return;
        }
        foreach (var it in list.Specs)
        {
            _vm.AddId(it.Id);
            SpecList.Items.Add(ProjectionSpecPageText.SpecLine(it));
        }
        foreach (var iv in list.Invalid) SpecList.Items.Add(ProjectionSpecPageText.InvalidLine(iv));
        StatusText.Text = ProjectionSpecPageText.ListStatus(list);
        _vm.EndRefresh();
    }

    private void OnSpecKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) OnShow(sender, new RoutedEventArgs());
    }

    private void OnSpecSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_vm.Loading || SpecList.SelectedIndex < 0 || SpecList.SelectedIndex >= _vm.Count) return;
        LoadSpec(_vm.IdAt(SpecList.SelectedIndex));
    }

    private void LoadSpec(string id)
    {
        if (_svc.ProjectionSpecs is null || string.IsNullOrWhiteSpace(id)) return;
        ClearErrors();
        var res = _svc.ProjectionSpecs.SpecShow(id);
        var shown = ProjectionSpecViewParser.Detail(res);
        if (shown is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Format("UxCode_ProjectionSpec_LoadFailedFormat", id);
            return;
        }
        SpecEditor.Text = shown.SpecText;
        DigestText.Text = ProjectionSpecPageText.DetailDigest(shown);
        ShowIssues(shown.Issues);
        StatusText.Text = ProjectionSpecPageText.LoadedStatus(id, shown);
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshAll();

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (SpecList.SelectedIndex < 0 || SpecList.SelectedIndex >= _vm.Count)
        {
            StatusText.Text = UxText.Get("UxCode_ProjectionSpec_SelectSpecFirst");
            return;
        }
        LoadSpec(_vm.IdAt(SpecList.SelectedIndex));
    }

    private ProjectionSpecDraft? ReadSpec()
    {
        if (ProjectionSpecRequestJson.TryReadSpec(SpecEditor.Text, out var draft, out var error)) return draft;
        ErrorText.Text = error;
        return null;
    }

    private ProjectionSpecSourcesDraft? ReadSources()
    {
        if (ProjectionSpecRequestJson.TryReadSources(SourcesEditor.Text, out var sources, out var error)) return sources;
        ErrorText.Text = error;
        return null;
    }

    private string SourceGraph() => (SourceGraphBox.Text ?? "").Trim();

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (_svc.ProjectionSpecs is null) return;
        ClearErrors();
        PlacementList.Items.Clear();
        var spec = ReadSpec();
        if (spec is null) return;
        var res = _svc.ProjectionSpecs.SpecValidate(ProjectionSpecRequestJson.Spec(spec));
        var v = ProjectionSpecViewParser.Validation(res);
        if (v is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_ProjectionSpec_ValidateFailed");
            return;
        }
        ShowIssues(v.Issues);
        DigestText.Text = ProjectionSpecPageText.ValidationDigest(v);
        StatusText.Text = ProjectionSpecPageText.ValidationStatus(v);
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        if (_svc.ProjectionSpecs is null) return;
        ClearErrors();
        PlacementList.Items.Clear();
        var spec = ReadSpec();
        if (spec is null) return;
        var sources = ReadSources();
        if (ErrorText.Text.Length > 0) return;
        var res = _svc.ProjectionSpecs.SpecPreview(ProjectionSpecRequestJson.Spec(spec), ProjectionSpecRequestJson.Sources(sources), SourceGraph());
        var p = ProjectionSpecViewParser.Preview(res);
        if (p is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_ProjectionSpec_PreviewFailed");
            return;
        }
        ShowIssues(p.Issues);
        ShowPlacements(p.Placements);
        DigestText.Text = ProjectionSpecPageText.PreviewDigest(p);
        StatusText.Text = ProjectionSpecPageText.PreviewStatus(p);
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (_svc.ProjectionSpecs is null) return;
        ClearErrors();
        if (ConfirmCheck.IsChecked != true)
        {
            StatusText.Text = UxText.Get("UxCode_ProjectionSpec_ApplyConfirmRequired");
            return;
        }
        var spec = ReadSpec();
        if (spec is null) return;
        var sources = ReadSources();
        if (ErrorText.Text.Length > 0) return;
        var res = _svc.ProjectionSpecs.SpecApply(ProjectionSpecRequestJson.Spec(spec), true, ProjectionSpecRequestJson.Sources(sources), SourceGraph());
        var a = ProjectionSpecViewParser.Apply(res);
        if (a is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_ProjectionSpec_ApplyFailed");
            return;
        }
        ShowIssues(null);
        ShowPlacements(a.Placements);
        DigestText.Text = ProjectionSpecPageText.ApplyDigest(a);
        StatusText.Text = ProjectionSpecPageText.ApplyStatus(a);
    }
}
