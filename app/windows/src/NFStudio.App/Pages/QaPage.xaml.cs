using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Qa;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-32 长文→问答 Studio 页：qa-rule-list/show、qa-list/show/history/source-map 只读；qa-confirm/edit/delete/reproject 写（需勾选确认）。
/// 候选问答列表：每条 Q+A 成对，status/effective_status 文字标记；坏来源/无来源/outdated 的 confirmed 显示有效状态降级（不得显示已确认）。
/// 选中一条显示 source_refs（source_id/kind/ref/version/digest/path/locator/quote）可跳回原 point 块；qa-source-map 列出 source→items。
/// 全部经 QaService 调同一 core op（与 CLI/MCP 同 set_digest/map_digest）；键盘：列表回车；按钮 AccessKey；读屏 AutomationProperties.Name/LiveSetting；不只颜色。
/// 调用链：QaService（qa-show / qa-source-map / qa-confirm / qa-edit / qa-delete / qa-reproject 等核心 op）。本机 WinUI 构建/UI smoke 未实跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class QaPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly QaPageViewModel _vm = new();

    public QaPage()
    {
        InitializeComponent();
    }


    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.Qa?.Root ?? "(未就绪)") +
            " · 来源：<root>/projections（V6-30 只读）+ <root>/point-units（V6-26 只读）；规则：<root>/qa-rules；问答集：<root>/qa-sets；旧版：<root>/qa-set-history";
        RefreshList();
    }


    private void RefreshList()
    {
        if (_svc.Qa is null)
        {
            StatusText.Text = "问答服务未就绪：" + (_svc.Error ?? "请稍后重试");
            return;
        }
        SetList.Items.Clear();
        var res = _svc.Qa.List();
        var list = QaViewParser.List(res);
        if (list is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取问答集列表失败";
            return;
        }
        foreach (var o in list.Sets)
        {
            var pending = o.Pending;
            var sc = o.StatusCounts;
            SetList.Items.Add(o.Id + " · " + o.Title + " · state=" + o.State + " · ready=" + o.Ready +
                " · items=" + o.ItemCount + " · status(candidate=" + (sc?.Candidate ?? "") + " needs_review=" + (sc?.NeedsReview ?? "") +
                " confirmed=" + (sc?.Confirmed ?? "") + " deleted=" + (sc?.Deleted ?? "") + ") · pending(changed=" + (pending?.Changed ?? "") +
                " added=" + (pending?.Added ?? "") + " removed=" + (pending?.Removed ?? "") + " unchanged=" + (pending?.Unchanged ?? "") + ") · digest=" + QaText.Short(o.SetDigest));
        }
        StatusText.Text = "问答集数：" + list.Count + "（只读列表；选择后点「加载问答集」或回车）";
    }

    private void OnRefresh(object sender, RoutedEventArgs e) { RefreshList(); }

    private string IdFromSelection()
    {
        if (!string.IsNullOrWhiteSpace(SetIdBox.Text)) return SetIdBox.Text.Trim();
        var line = (SetList.SelectedItem?.ToString() ?? "").Trim();
        if (line.Length == 0) return "";
        return line.Split(' ')[0];
    }

    private void OnSetSelected(object sender, SelectionChangedEventArgs e)
    {
        var id = IdFromSelection();
        if (id.Length > 0) SetIdBox.Text = id;
    }

    private void OnSetKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadSet();
    }

    private void OnLoad(object sender, RoutedEventArgs e) => LoadSet();

    private void OnRule(object sender, RoutedEventArgs e)
    {
        if (_svc.Qa is null) return;
        var res = _svc.Qa.RuleShow("qa_one_per_point");
        var view = QaViewParser.Rule(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            return;
        }
        var rule = view.Rule;
        StatusText.Text = "规则 " + view.Id + "（builtin=" + view.Builtin + "）：question=" + (rule?.Question ?? "") +
            " · answer=" + (rule?.Answer ?? "") + " · source_kind=" + (rule?.SourceKind ?? "") + " · one_per_source=" + (rule?.OnePerSource ?? "") +
            " · status=" + (rule?.Status ?? "") + " · max_items=" + (rule?.MaxItems ?? "") + " · rule_digest=" + QaText.Short(view.RuleDigest) + " · valid=" + view.Valid;
    }

    private static string StatusTag(string status, string effective, string state)
    {
        if (status == "confirmed" && effective != "confirmed")
            return "[CONFIRMED→降级 " + effective + "，不得显示已确认]";
        return "[" + status + "/有效 " + effective + "]";
    }

    private void LoadSet()
    {
        if (_svc.Qa is null) return;
        var id = IdFromSelection();
        if (id.Length == 0) { StatusText.Text = "请选择或输入 set id（qaset_...）"; return; }
        var res = _svc.Qa.Show(id);
        var sh = QaViewParser.Show(res);
        if (sh is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "加载问答集失败";
            return;
        }
        ErrorText.Text = "";
        _vm.ApplySet(id, sh);
        SetIdBox.Text = id;
        ItemList.Items.Clear();
        foreach (var o in _vm.Items)
        {
            var qid = o.QaId;
            var state = o.State;
            var tag = state == "outdated" ? "[OUTDATED]" : (state == "invalid" ? "[INVALID]" : (state == "removed" ? "[REMOVED]" : (state == "deleted" ? "[DELETED]" : "[fresh]")));
            var q = o.Question;
            var qShort = q.Length > 42 ? q.Substring(0, 42) + "…" : q;
            ItemList.Items.Add(tag + " #" + o.Ordinal + " " + StatusTag(o.Status, o.EffectiveStatus, state) +
                " " + qid + " · " + qShort);
        }
        SetDigestText.Text = "set_digest=" + _vm.CurrentDigest + " · state=" + sh.State + " · ready=" + sh.Ready +
            " · rule=" + sh.RuleId + " v" + sh.RuleVersion + " digest=" + QaText.Short(sh.RuleDigest) +
            " · rule_changed=" + sh.RuleChanged + " · source_graph=" + sh.SourceGraphId +
            " · effective_status_counts=" + sh.EffectiveStatusCounts +
            (sh.Historical ? " · historical snapshot" : "");
        if (sh.Issues.Count > 0)
            ErrorText.Text = string.Join("\n", sh.Issues.Select(i => "[" + i.Code + "] " + i.Path + " " + i.Message + " → 修复：" + i.Fix));
        var ps = sh.PendingSummary;
        StatusText.Text = "已加载问答集 " + id + "（" + _vm.Items.Count + " 条" +
            (sh.State == "outdated" ? "；pending changed=" + (ps?.Changed ?? "") + " added=" + (ps?.Added ?? "") + " removed=" + (ps?.Removed ?? "") + " unchanged=" + (ps?.Unchanged ?? "") + "，点「重投影」应用" : "") +
            "；状态行有文字标记）";
        if (sh.State == "invalid") StatusText.Text += " · 语义校验未通过（看错误区）；坏来源/无来源的 confirmed 显示为有效状态降级";
    }

    private void OnItemSelected(object sender, SelectionChangedEventArgs e) => ShowSelectedItem();

    private void OnItemKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) ShowSelectedItem();
    }

    private void ShowSelectedItem()
    {
        var i = ItemList.SelectedIndex;
        if (i < 0 || i >= _vm.Items.Count) return;
        var o = _vm.Items[i];
        _vm.SelectItem(o);
        var lines = new List<string>
        {
            "qa item " + _vm.SelectedItem + " · ordinal=" + o.Ordinal + " · state=" + o.State + " · status=" + o.Status + " · effective_status=" + o.EffectiveStatus,
            "Q: " + o.Question,
            "A: " + o.Answer,
            "item_digest=" + o.ItemDigest + " · edits_count=" + o.EditsCount + " · history_count=" + o.HistoryCount,
            "edits=" + o.Edits + " · history=" + o.History
        };
        foreach (var ro in o.SourceRefs)
        {
            lines.Add("source_ref（可跳回原块）: source_id=" + ro.SourceId + " kind=" + ro.Kind + " ref=" + ro.Ref +
                " v" + ro.Version + " digest=" + ro.Digest + " path=" + ro.Path + " locator=" + ro.Locator);
            lines.Add("quote: " + ro.Quote);
        }
        ItemDetailText.Text = string.Join("\n", lines);
        QuestionBox.Text = o.Question;
        AnswerBox.Text = o.Answer;
    }

    private bool EnsureWritable()
    {
        if (_svc.Qa is null) return false;
        if (_vm.SetId.Length == 0) { StatusText.Text = "请先加载问答集"; return false; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = "写操作需先勾选「确认写入」（零副作用）"; return false; }
        return true;
    }

    private void OnConfirm(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_vm.SelectedItem.Length == 0) { StatusText.Text = "请先在候选问答列表里选一条"; return; }
        var res = _svc.Qa.Require().Confirm(_vm.SetId, _vm.SelectedItem, true, NoteBox.Text, _vm.CurrentDigest);
        HandleWrite(res, "已确认 " + _vm.SelectedItem + "（门槛：来源有效且非 outdated；无来源/坏来源不会 confirmed）");
    }

    private void OnEdit(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_vm.SelectedItem.Length == 0) { StatusText.Text = "请先在候选问答列表里选一条"; return; }
        var q = QuestionBox.Text;
        var a = AnswerBox.Text;
        if (string.IsNullOrWhiteSpace(q) && string.IsNullOrWhiteSpace(a)) { StatusText.Text = "qa-edit 至少填 question 或 answer 之一（非空）"; return; }
        var res = _svc.Qa.Require().Edit(_vm.SetId, _vm.SelectedItem, string.IsNullOrWhiteSpace(q) ? null : q, string.IsNullOrWhiteSpace(a) ? null : a, true, NoteBox.Text, _vm.CurrentDigest);
        HandleWrite(res, "已改写 " + _vm.SelectedItem + "（source_refs 保留；status→needs_review；追加 edits/history）");
    }

    private void OnDelete(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        if (_vm.SelectedItem.Length == 0) { StatusText.Text = "请先在候选问答列表里选一条"; return; }
        var res = _svc.Qa.Require().Delete(_vm.SetId, _vm.SelectedItem, true, NoteBox.Text, _vm.CurrentDigest);
        HandleWrite(res, "已删除 " + _vm.SelectedItem + "（deleted tombstone 不消失；来源/历史保留；其它 item 不动）");
    }

    private void OnReproject(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var res = _svc.Qa.Require().Reproject(_vm.SetId, true, _vm.CurrentDigest);
        HandleWrite(res, "已重投影（保留 edits；只更新 changed/added/removed；confirmed 遇源改版降 needs_review；旧 set 快照保留）");
    }

    private void OnSourceMap(object sender, RoutedEventArgs e)
    {
        if (_svc.Qa is null) return;
        if (_vm.SetId.Length == 0) { StatusText.Text = "请先加载问答集"; return; }
        var res = _svc.Qa.SourceMap(_vm.SetId);
        var m = QaViewParser.SourceMap(res);
        if (m is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取来源地图失败";
            return;
        }
        MapList.Items.Clear();
        foreach (var o in m.BySource)
        {
            var st = o.State;
            var tag = st == "valid" ? "[SOURCE VALID]" : (st == "outdated" ? "[SOURCE OUTDATED]" : (st == "invalid" ? "[SOURCE INVALID]" : (st == "zero" ? "[ZERO]" : "[EXCLUDED KIND]")));
            MapList.Items.Add(tag + " " + o.SourceId + " → " + o.Count + " item(s) · ref=" + o.Ref +
                " · recorded=" + QaText.Short(o.RecordedDigest) + " current=" + QaText.Short(o.CurrentDigest) +
                " · path=" + o.Path + " locator=" + o.Locator);
            foreach (var mo in o.Items)
            {
                MapList.Items.Add("   → " + mo.QaId + " " + StatusTag(mo.Status, mo.EffectiveStatus, o.State) +
                    " · " + mo.Question + " · " + mo.Path);
            }
        }
        foreach (var mm in m.Missing)
        {
            MapList.Items.Add("[MISSING SOURCE] " + mm.SourceId + " · reason=" + mm.Reason + " · " + mm.Message);
            foreach (var mo in mm.Items)
            {
                MapList.Items.Add("   → " + mo.QaId + " " + StatusTag(mo.Status, mo.EffectiveStatus, "invalid") + " · " + mo.Question);
            }
        }
        StatusText.Text = "qa-source-map state=" + m.State + " · items=" + m.ItemCount + " · sources=" + m.SourceCount +
            " · links=" + m.LinkCount + " · missing=" + m.MissingCount + " · map_digest=" + QaText.Short(m.MapDigest);
    }

    private void HandleWrite(CoreResponse res, string okMessage)
    {
        var op = QaViewParser.Write(res);
        if (op is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "写操作失败（未写入/按核心错误零写入）";
            return;
        }
        ErrorText.Text = "";
        _vm.ApplyWrite(op);
        StatusText.Text = okMessage + " · changed=" + op.ChangedCount + " · added=" + op.AddedCount +
            " · removed=" + op.RemovedCount + " · untouched=" + op.Untouched +
            " · set_digest=" + QaText.Short(op.SetDigest) + (op.Already ? " · already（幂等，未写盘）" : "");
        RefreshList();
        LoadSet();
    }
}
