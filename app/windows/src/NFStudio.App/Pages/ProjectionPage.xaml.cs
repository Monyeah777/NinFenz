using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Projection;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-30 同源多形投影 Studio 页：projection-list/show/history/impact 只读；projection-reproject/tweak/reset 写（需勾选确认）。
/// 左：来源图 sources（point_unit/computed_number/quantity typed ref + recorded/current digest + link）；中：三形态 placements
/// （form/unit_id/path/source_id/source_digest/render_digest/rendered/tweak/state）；影响面列表逐条 form/path/old→new digest，
/// 选中时高亮并可跳对应 placement。全部经 ProjectionService 调同一 core op（与 CLI/MCP 同 projection_digest/impact_digest）。
/// 键盘：列表回车加载/跳转；按钮 AccessKey；读屏：AutomationProperties.Name + LiveSetting；状态文字化不只颜色。
/// 调用链：ProjectionService（projection-show / projection-impact / projection-reproject / projection-tweak / projection-reset 等核心 op）。
/// A-02：JSON 读面已移到 Domain/Projection 的 typed view / parser / text / view model；页面只留 UI、XAML 事件与服务调用。
/// 本机 WinUI 构建/UI smoke 未实跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class ProjectionPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly ProjectionPageViewModel _vm = new();

    private IReadOnlyList<ProjectionListItemView> _graphs = Array.Empty<ProjectionListItemView>();
    private IReadOnlyList<ProjectionImpactAffectedView> _affected = Array.Empty<ProjectionImpactAffectedView>();

    private void ClearReview()
    {
        ConfirmBox.IsChecked = false;
        _vm.Clear();
        _affected = Array.Empty<ProjectionImpactAffectedView>();
        PlacementList.Items.Clear();
        SourceList.Items.Clear();
        ImpactList.Items.Clear();
        PlacementDetailText.Text = ProjectionDigestText.Text = "";
    }

    public ProjectionPage()
    {
        InitializeComponent();
        EmphasisBox.Items.Add(UxText.Get("UxCode_Projection_EmphasisNone"));
        EmphasisBox.Items.Add("strong");
        EmphasisBox.Items.Add("em");
        EmphasisBox.SelectedIndex = 0;
        IdBox.TextChanged += (_, _) => { if (IdBox.Text.Trim() != _vm.GraphId) ClearReview(); };
        foreach (var box in new[] { PrefixBox, SuffixBox, LabelBox })
            box.TextChanged += (_, _) => ConfirmBox.IsChecked = false;
        EmphasisBox.SelectionChanged += (_, _) => ConfirmBox.IsChecked = false;
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_Projection_RootTextFormat",
            _svc.Projections?.Root ?? UxText.Get("UxCode_Projection_RootNotReady"));
        RefreshList();
    }

    private void RefreshList()
    {
        if (_svc.Projections is null)
        {
            StatusText.Text = UxText.Format("UxCode_Projection_ServiceNotReadyFormat",
                _svc.Error ?? UxText.Get("UxCode_Projection_RetryLater"));
            return;
        }
        ClearReview();
        ProjectionList.Items.Clear();
        var res = _svc.Projections.List();
        var list = ProjectionViewParser.Listing(res);
        if (list is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_Projection_ListLoadFailed");
            return;
        }
        _graphs = list.Projections;
        foreach (var p in list.Projections) ProjectionList.Items.Add(ProjectionPageText.ListLine(p));
        StatusText.Text = ProjectionPageText.ListStatus(list);
    }

    private void OnRefresh(object sender, RoutedEventArgs e) { RefreshList(); }

    private string IdFromSelection()
    {
        if (!string.IsNullOrWhiteSpace(IdBox.Text)) return IdBox.Text.Trim();
        return "";
    }

    private void OnProjectionSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = ProjectionList.SelectedIndex;
        if (i >= 0 && i < _graphs.Count) IdBox.Text = _graphs[i].Id;
    }

    private void OnProjectionKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadProjection();
    }

    private void OnLoad(object sender, RoutedEventArgs e) => LoadProjection();

    private void OnImpact(object sender, RoutedEventArgs e) => LoadImpact();

    private void LoadProjection()
    {
        if (_svc.Projections is null) return;
        var id = IdFromSelection();
        if (id.Length == 0) { StatusText.Text = UxText.Get("UxCode_Projection_SelectGraphIdRequired"); return; }
        ClearReview();
        var res = _svc.Projections.Show(id);
        var sh = ProjectionViewParser.Detail(res);
        if (!res.Ok || sh is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_Projection_LoadFailed");
            return;
        }
        ErrorText.Text = "";
        _vm.AcceptDetail(id, sh);
        IdBox.Text = id;
        SourceList.Items.Clear();
        PlacementList.Items.Clear();
        foreach (var s in sh.Sources) SourceList.Items.Add(ProjectionPageText.SourceLine(s));
        foreach (var p in sh.Placements) PlacementList.Items.Add(ProjectionPageText.PlacementLine(p));
        ProjectionDigestText.Text = ProjectionPageText.DetailSummary(sh);
        if (sh.Issues.Count > 0) ErrorText.Text = ProjectionPageText.IssueLines(sh.Issues);
        StatusText.Text = ProjectionPageText.LoadedStatus(id, _vm.PlacementIds.Count);
        LoadImpact();
    }

    private void LoadImpact()
    {
        if (_svc.Projections is null) return;
        var id = IdFromSelection();
        if (id.Length == 0) return;
        if (id != _vm.GraphId) { LoadProjection(); return; }
        ConfirmBox.IsChecked = false;
        _vm.Review(null);
        var res = _svc.Projections.Impact(id);
        ImpactList.Items.Clear();
        var imp = ProjectionViewParser.Impact(res);
        if (imp is null)
        {
            ErrorText.Text = Err(res);
            return;
        }
        _vm.Review(imp);
        _affected = imp.Affected;
        ErrorText.Text = _vm.Impact is null ? UxText.Get("UxCode_Studio_ReviewGraph") : "";
        foreach (var a in imp.Affected) ImpactList.Items.Add(ProjectionPageText.ImpactLine(a));
        StatusText.Text = ProjectionPageText.ImpactStatus(imp);
        if (imp.Issues.Count > 0) ErrorText.Text = ProjectionPageText.IssueLines(imp.Issues);
    }

    private void OnImpactSelected(object sender, SelectionChangedEventArgs e) => JumpToSelectedImpact();

    private void JumpToSelectedImpact()
    {
        var line = ImpactList.SelectedItem?.ToString() ?? "";
        if (line.Length == 0) return;
        var index = ImpactList.SelectedIndex;
        if (index < 0 || index >= _affected.Count) return;
        var pid = _affected[index].PlacementId;
        _vm.SelectPlacement(pid);
        var idx = _vm.PlacementIndex(pid);
        if (idx >= 0 && idx < PlacementList.Items.Count) PlacementList.SelectedIndex = idx;
        PlacementDetailText.Text = UxText.Format("UxCode_Projection_JumpedPlacementFormat", pid, line);
    }

    private void OnImpactKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) JumpToSelectedImpact();
    }

    private void OnPlacementSelected(object sender, SelectionChangedEventArgs e) => ShowSelectedPlacement();

    private void ShowSelectedPlacement()
    {
        ConfirmBox.IsChecked = false;
        _vm.SelectPlacement("");
        var i = PlacementList.SelectedIndex;
        if (i < 0 || i >= _vm.PlacementIds.Count) return;
        var pid = _vm.PlacementIdAt(i);
        _vm.SelectPlacement(pid);
        if (_svc.Projections is null || _vm.GraphId.Length == 0) return;
        var res = _svc.Projections.Show(_vm.GraphId);
        var sh = ProjectionViewParser.Detail(res);
        if (!res.Ok || sh is null || sh.ProjectionDigest != _vm.CurrentDigest)
        {
            ClearReview();
            StatusText.Text = UxText.Get("UxCode_Studio_ReviewGraph");
            return;
        }
        foreach (var p in sh.Placements)
        {
            if (p.Id != pid) continue;
            PlacementDetailText.Text = ProjectionPageText.PlacementDetail(p, _vm.SelectedPlacement);
            return;
        }
    }

    private void OnPlacementKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) ShowSelectedPlacement();
    }

    private ProjectionTweakDraft BuildTweak() =>
        ProjectionTweakDraft.FromInputs(PrefixBox.Text, SuffixBox.Text, LabelBox.Text, EmphasisBox.SelectedIndex);

    private bool EnsureWritable()
    {
        if (_svc.Projections is null) return false;
        if (_vm.GraphId.Length == 0) { StatusText.Text = UxText.Get("UxCode_Projection_LoadFirst"); return false; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = UxText.Get("UxCode_Projection_ConfirmWriteRequired"); return false; }
        if (_vm.SelectedPlacement.Length == 0) { StatusText.Text = UxText.Get("UxCode_Projection_SelectPlacementRequired"); return false; }
        return ConsumeReview(true);
    }

    private bool ConsumeReview(bool placement)
    {
        ConfirmBox.IsChecked = false;
        if (_vm.CanWrite(IdBox.Text.Trim(), placement)) return true;
        StatusText.Text = UxText.Get("UxCode_Studio_ReviewGraph");
        return false;
    }

    private void OnTweak(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var t = BuildTweak();
        if (t.IsEmpty) { StatusText.Text = UxText.Get("UxCode_Projection_TweakNeedsField"); return; }
        var res = _svc.Projections.Require().Tweak(_vm.GraphId, _vm.SelectedPlacement, ProjectionRequestJson.Tweak(t), true, _vm.CurrentDigest);
        HandleWrite(res, UxText.Format("UxCode_Projection_TweakedFormat", _vm.SelectedPlacement));
    }

    private void OnReset(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var res = _svc.Projections.Require().Reset(_vm.GraphId, _vm.SelectedPlacement, true, _vm.CurrentDigest);
        HandleWrite(res, UxText.Format("UxCode_Projection_ResetFormat", _vm.SelectedPlacement));
    }

    private void OnReproject(object sender, RoutedEventArgs e)
    {
        if (_svc.Projections is null) return;
        if (_vm.GraphId.Length == 0) { StatusText.Text = UxText.Get("UxCode_Projection_LoadFirst"); return; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = UxText.Get("UxCode_Projection_ReprojectConfirmRequired"); return; }
        if (!ConsumeReview(false)) return;
        var res = _svc.Projections.Reproject(_vm.GraphId, true, _vm.CurrentDigest, expectImpactDigest: _vm.ImpactDigest);
        HandleWrite(res, UxText.Get("UxCode_Projection_Reprojected"));
    }

    private void HandleWrite(CoreResponse res, string okMessage)
    {
        var op = ProjectionViewParser.Write(res);
        if (!res.Ok || op is null)
        {
            _vm.Review(null);
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_Projection_WriteFailed");
            return;
        }
        ErrorText.Text = "";
        StatusText.Text = ProjectionPageText.WriteStatus(okMessage, op);
        RefreshList();
        LoadProjection();
    }
}
