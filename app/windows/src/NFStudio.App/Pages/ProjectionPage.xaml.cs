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

    public ProjectionPage()
    {
        InitializeComponent();
        EmphasisBox.Items.Add("(无)");
        EmphasisBox.Items.Add("strong");
        EmphasisBox.Items.Add("em");
        EmphasisBox.SelectedIndex = 0;
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.Projections?.Root ?? "(未就绪)") +
            " · 来源本体：<root>/point-units、<root>/computed-numbers（只读引用不复制）；投影：<root>/projections、<root>/projection-history";
        RefreshList();
    }

    private void RefreshList()
    {
        if (_svc.Projections is null)
        {
            StatusText.Text = "投影服务未就绪：" + (_svc.Error ?? "请稍后重试");
            return;
        }
        ProjectionList.Items.Clear();
        var res = _svc.Projections.List();
        var list = ProjectionViewParser.Listing(res);
        if (list is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取 projection 列表失败";
            return;
        }
        foreach (var p in list.Projections) ProjectionList.Items.Add(ProjectionPageText.ListLine(p));
        StatusText.Text = ProjectionPageText.ListStatus(list);
    }

    private void OnRefresh(object sender, RoutedEventArgs e) { RefreshList(); }

    private string IdFromSelection()
    {
        if (!string.IsNullOrWhiteSpace(IdBox.Text)) return IdBox.Text.Trim();
        var line = (ProjectionList.SelectedItem?.ToString() ?? "").Trim();
        if (line.Length == 0) return "";
        return line.Split(' ')[0];
    }

    private void OnProjectionSelected(object sender, SelectionChangedEventArgs e)
    {
        var id = IdFromSelection();
        if (id.Length > 0) IdBox.Text = id;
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
        if (id.Length == 0) { StatusText.Text = "请选择或输入 projection graph id"; return; }
        var res = _svc.Projections.Show(id);
        var sh = ProjectionViewParser.Detail(res);
        if (sh is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "加载投影失败";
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
        var res = _svc.Projections.Impact(id);
        ImpactList.Items.Clear();
        var imp = ProjectionViewParser.Impact(res);
        if (imp is null)
        {
            ErrorText.Text = Err(res);
            return;
        }
        foreach (var a in imp.Affected) ImpactList.Items.Add(ProjectionPageText.ImpactLine(a));
        StatusText.Text = ProjectionPageText.ImpactStatus(imp);
        if (imp.Issues.Count > 0) ErrorText.Text = ProjectionPageText.IssueLines(imp.Issues);
    }

    private void OnImpactSelected(object sender, SelectionChangedEventArgs e) => JumpToSelectedImpact();

    private void JumpToSelectedImpact()
    {
        var line = ImpactList.SelectedItem?.ToString() ?? "";
        if (line.Length == 0) return;
        var pid = line.Split(' ')[0];
        _vm.SelectPlacement(pid);
        var idx = _vm.PlacementIndex(pid);
        if (idx >= 0 && idx < PlacementList.Items.Count) PlacementList.SelectedIndex = idx;
        PlacementDetailText.Text = "跳转到 placement " + pid + " · " + line;
    }

    private void OnImpactKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) JumpToSelectedImpact();
    }

    private void OnPlacementSelected(object sender, SelectionChangedEventArgs e) => ShowSelectedPlacement();

    private void ShowSelectedPlacement()
    {
        var i = PlacementList.SelectedIndex;
        if (i < 0 || i >= _vm.PlacementIds.Count) return;
        var pid = _vm.PlacementIdAt(i);
        _vm.SelectPlacement(pid);
        if (_svc.Projections is null || _vm.GraphId.Length == 0) return;
        var res = _svc.Projections.Show(_vm.GraphId);
        var sh = ProjectionViewParser.Detail(res);
        if (sh is null) return;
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
        if (_vm.GraphId.Length == 0) { StatusText.Text = "请先加载投影"; return false; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = "写操作需先勾选「确认写入」（零副作用）"; return false; }
        if (_vm.SelectedPlacement.Length == 0) { StatusText.Text = "请先在 placements 列表选一个 placement"; return false; }
        return true;
    }

    private void OnTweak(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var t = BuildTweak();
        if (t.IsEmpty) { StatusText.Text = "tweak 至少填 prefix/suffix/label/emphasis 之一"; return; }
        var res = _svc.Projections.Require().Tweak(_vm.GraphId, _vm.SelectedPlacement, ProjectionRequestJson.Tweak(t), true, _vm.CurrentDigest);
        HandleWrite(res, "已本地微调 " + _vm.SelectedPlacement + "（来源链保留）");
    }

    private void OnReset(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var res = _svc.Projections.Require().Reset(_vm.GraphId, _vm.SelectedPlacement, true, _vm.CurrentDigest);
        HandleWrite(res, "已还原 " + _vm.SelectedPlacement + " 到 canonical source（来源链不变）");
    }

    private void OnReproject(object sender, RoutedEventArgs e)
    {
        if (_svc.Projections is null) return;
        if (_vm.GraphId.Length == 0) { StatusText.Text = "请先加载投影"; return; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = "重投影需要先勾选「确认写入」（零副作用）"; return; }
        var res = _svc.Projections.Reproject(_vm.GraphId, true, _vm.CurrentDigest);
        HandleWrite(res, "已重投影 affected placements（fresh 字节不变；旧 projection 快照保留）");
    }

    private void HandleWrite(CoreResponse res, string okMessage)
    {
        var op = ProjectionViewParser.Write(res);
        if (op is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "写操作失败（未写入/按核心错误零写入）";
            return;
        }
        ErrorText.Text = "";
        StatusText.Text = ProjectionPageText.WriteStatus(okMessage, op);
        RefreshList();
        LoadProjection();
    }
}
