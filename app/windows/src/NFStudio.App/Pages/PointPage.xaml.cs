using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Point;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-26 要点单元（Point Unit）Studio 页：要点库（列表/搜索/新建）→ 详情（statement/来源/证据状态/版本/digest）
/// → 来源跳 claim/input 定位 → 被谁引用 usage 清单（count/list/kind 一致，locator 可跳，stale 文字+图标）
/// → 改 statement 一次 + if_match_digest 保存 → 旧 view 标 stale → 重渲染后 longform 段落 / card 一句 / qa 摘要同源同步。
/// 全部经 PointService 走同一 Rust 核心 op，与 CLI/MCP 同 point_digest/render_digest/usage_digest；不在 C# 另造 digest/usage。
/// 键盘可达（Tab/Enter/Space 列表项）、AutomationProperties.Name、LiveSetting 读屏；状态/错误用文字表达、不只颜色。
/// UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// A-02：读/展示/操作路径经 Domain/Point 的 typed view model；本页不再接触 JSON 节点。
/// </summary>
public sealed partial class PointPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private PointPageViewModel? _vm;
    private List<PointListItemView?>? _points;
    private List<PointSourceRefView>? _sources;
    private List<PointUsageRowView?>? _usageRows;
    private PointUnitView? _point;
    private string _digest = "";

    public PointPage()
    {
        InitializeComponent();
    }


    private void SetStatus(string s) => StatusText.Text = s;
    private void SetError(string s) => ErrorText.Text = s;

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_Point_RootTextFormat", _svc.Points?.Root ?? UxText.Get("UxCode_Point_RootNotInitialized"));
        _vm = new PointPageViewModel(_svc.Points.Require());
        LoadList(SearchBox.Text);
    }


    private int SelectedIndex(ListView list)
    {
        var s = (list.SelectedItem?.ToString() ?? "").Trim();
        var bar = s.IndexOf('｜');
        if (bar <= 0) return -1;
        return int.TryParse(s.Substring(0, bar), out var idx) ? idx : -1;
    }

    // ---------------------------------------------------------------- library

    private void LoadList(string? query)
    {
        if (_vm is null) return;
        SetError("");
        var call = _vm.List(query);
        if (call.Value is { Points: { } pts } list)
        {
            _points = pts;
            PointsList.Items.Clear();
            ResetPointsState();
            for (var pos = 0; pos < pts.Count; pos++)
            {
                if (pts[pos] is not { } p) continue;
                PointsList.Items.Add(PointText.ListLine(pos, p));
            }
            if (pts.Count == 0) ShowPointsEmpty(UxText.Get("UxCode_Point_EmptyLibraryHint")); else ResetPointsState();
            LibraryStatus.Text = PointText.LibraryStatus(list);
        }
        else SetError(Err(call.Response));
    }

    private void OnSearch(object sender, RoutedEventArgs e) => LoadList(SearchBox.Text);

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        SetError("");
        if (ConfirmCheck.IsChecked != true) { SetError(UxText.Get("UxCode_Point_CreateConfirmRequired")); return; }
        var parsed = PointPageViewModel.ParseSource(NewSourceBox.Text);
        if (parsed.Source is not { } source) { SetError(parsed.Error ?? ""); return; }
        var call = _vm.Create(NewTitleBox.Text ?? "", NewStatementBox.Text ?? "", source, NewLabelsBox.Text, true, null, (ByBox.Text ?? "").Trim());
        if (call.Value is { Point: { } p } r)
        {
            SetStatus(PointText.CreatedStatus(r));
            LoadList(SearchBox.Text);
            LoadPoint(p.Id ?? "");
        }
        else SetError(Err(call.Response));
    }

    private void OnPointSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = SelectedIndex(PointsList);
        if (idx >= 0 && _points is not null && idx < _points.Count && _points[idx] is { } p) LoadPoint(p.Id ?? "");
    }

    private void OnPointKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter || e.Key == Windows.System.VirtualKey.Space)
        {
            var idx = SelectedIndex(PointsList);
            if (idx >= 0 && _points is not null && idx < _points.Count && _points[idx] is { } p) { LoadPoint(p.Id ?? ""); e.Handled = true; }
        }
    }

    // ---------------------------------------------------------------- detail / source

    private void LoadPoint(string id)
    {
        if (_vm is null) return;
        SetError("");
        var call = _vm.Show(id);
        if (call.Value is not { Point: { } p } show) { SetError(Err(call.Response)); return; }
        _point = p;
        _digest = p.PointDigest ?? "";
        DetailText.Text = PointText.DetailText(show);
        if (!string.IsNullOrEmpty(EditStatementBox.Text) && EditStatementBox.Text != (p.Statement ?? "") && show.IsCurrent == true) { /* keep user's draft */ }
        else if (show.IsCurrent == true || string.IsNullOrEmpty(EditStatementBox.Text)) EditStatementBox.Text = p.Statement ?? "";
        if (show.Issues is { Count: > 0 } issues) SetError(PointText.IssuesError(issues));
        _sources = show.Sources;
        SourceList.Items.Clear();
        for (var i = 0; i < _sources.Count; i++)
        {
            if (_sources[i] is not { } src) continue;
            SourceList.Items.Add(PointText.SourceLine(i, src));
        }
        SourceJumpText.Text = PointText.SourceSummaryText(_sources.Count);
        VersionsText.Text = PointText.VersionsText(show.Versions);
        var pid = p.Id ?? "";
        HistoryText.Text = PointText.HistoryText(pid);
        LoadUsage(pid);
        LoadViews(pid);
    }

    private void ShowSourceJump(int idx)
    {
        if (_sources is null || idx < 0 || idx >= _sources.Count || _sources[idx] is not { } o) return;
        SourceJumpText.Text = PointText.SourceJump(o);
        SetStatus(UxText.Get("UxCode_Point_SourceLocatedStatus"));
    }

    private void OnSourceSelected(object sender, SelectionChangedEventArgs e) => ShowSourceJump(SelectedIndex(SourceList));

    private void OnSourceKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter || e.Key == Windows.System.VirtualKey.Space)
        {
            ShowSourceJump(SelectedIndex(SourceList)); e.Handled = true;
        }
    }

    // ---------------------------------------------------------------- usage

    private void LoadUsage(string id)
    {
        if (_vm is null) return;
        var call = _vm.Usage(id);
        if (call.Value is not { UsedBy: { } rows } u) { SetError(Err(call.Response)); return; }
        _usageRows = rows;
        UsageSummaryText.Text = PointText.UsageSummaryText(u);
        UsageList.Items.Clear();
        ResetUsageState();
        for (var i = 0; i < rows.Count; i++)
        {
            if (rows[i] is not { } row) continue;
            UsageList.Items.Add(PointText.UsageLine(i, row));
        }
        if (rows.Count == 0) ShowUsageEmpty(UxText.Get("UxCode_Point_NoUsageRowsHint")); else ResetUsageState();
        if (u.Invalid is { Count: > 0 } inv) SetError(PointText.UsageInvalidError(inv));
    }

    private void ShowUsageJump(int idx)
    {
        if (_vm is null) return;
        if (_usageRows is null || idx < 0 || idx >= _usageRows.Count || _usageRows[idx] is not { } row) return;
        UsageJumpText.Text = PointText.UsageJumpText(row);
        var call = _vm.ViewShow(row.ViewId ?? "");
        if (call.Value is { } st)
        {
            var form = st.Form ?? "";
            var text = st.RenderedText ?? "";
            if (form == "longform") LongformText.Text = text;
            else if (form == "card") CardText.Text = text;
            else if (form == "qa") QaText.Text = text;
            PreviewStateText.Text = PointText.PreviewFromUsageText(st);
        }
        else SetError(Err(call.Response));
    }

    private void OnUsageSelected(object sender, SelectionChangedEventArgs e) => ShowUsageJump(SelectedIndex(UsageList));

    private void OnUsageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter || e.Key == Windows.System.VirtualKey.Space)
        {
            ShowUsageJump(SelectedIndex(UsageList)); e.Handled = true;
        }
    }

    // ---------------------------------------------------------------- previews

    private void LoadViews(string id)
    {
        if (_vm is null) return;
        var call = _vm.Views(id);
        if (call.Value is not { } views) { SetError(Err(call.Response)); return; }
        var preview = PointText.Preview(views);
        LongformText.Text = preview.Longform;
        CardText.Text = preview.Card;
        QaQuestionText.Text = preview.QaQuestion;
        QaText.Text = preview.QaAnswer;
        PreviewStateText.Text = preview.StateText;
        PreviewDigestText.Text = preview.DigestText;
    }

    private void OnApplyForms(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        SetError("");
        if (_point is null) { SetError(UxText.Get("UxCode_Point_SelectPointFirst")); return; }
        if (ConfirmCheck.IsChecked != true) { SetError(UxText.Get("UxCode_Point_BindViewsConfirmRequired")); return; }
        var id = _point.Id ?? "";
        var views = _vm.Views(id);
        var existing = new HashSet<string>();
        if (views.Value is { Views: { } va })
            foreach (var v in va) if (v is not null) existing.Add(v.Form ?? "");
        var by = (ByBox.Text ?? "").Trim();
        var forms = new[] {
            new { Form = "longform", Doc = "guide-main", Path = "body/0", Q = (string?)null },
            new { Form = "card", Doc = "card-3", Path = "cards[0].line", Q = (string?)null },
            new { Form = "qa", Doc = "faq-1", Path = "qa[0].answer", Q = (string?)UxText.Get("UxCode_Point_DefaultQaQuestion") },
        };
        var made = 0;
        foreach (var f in forms)
        {
            if (existing.Contains(f.Form)) continue;
            var call = _vm.ViewCreate(f.Form, id, f.Doc, f.Path, true, f.Q, by);
            if (call.Value is not null) made++; else { SetError(Err(call.Response)); return; }
        }
        SetStatus(UxText.Format("UxCode_Point_BoundViewsStatusFormat", made));
        LoadPoint(id);
    }

    // ---------------------------------------------------------------- edit / rerender

    private void OnEdit(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        SetError("");
        if (_point is null) { SetError(UxText.Get("UxCode_Point_SelectPointFirst")); return; }
        if (ConfirmCheck.IsChecked != true) { SetError(UxText.Get("UxCode_Point_EditConfirmRequired")); return; }
        var id = _point.Id ?? "";
        var call = _vm.Edit(id, _digest, EditStatementBox.Text ?? "", EditNoteBox.Text, (ByBox.Text ?? "").Trim());
        if (call.Value is { Point: { } p } r)
        {
            if (r.Already == true) { SetStatus(PointText.EditAlreadyStatus(r)); return; }
            SetStatus(PointText.EditSavedStatus(r));
            EditNoteBox.Text = "";
            LoadList(SearchBox.Text);
            LoadPoint(id);
        }
        else SetError(Err(call.Response));
    }

    private void OnRerender(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        SetError("");
        if (_point is null) { SetError(UxText.Get("UxCode_Point_SelectPointFirst")); return; }
        if (ConfirmCheck.IsChecked != true) { SetError(UxText.Get("UxCode_Point_RerenderConfirmRequired")); return; }
        var id = _point.Id ?? "";
        var by = (ByBox.Text ?? "").Trim();
        var res = _svc.Points.Require().Render(id, true, null, null, by);
        var call = _vm.Render(res);
        if (call.Value is { } r)
        {
            SetStatus(PointText.RerenderStatus(r));
            LoadPoint(id);
        }
        else SetError(Err(call.Response));
    }
}
