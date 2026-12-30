using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Mapping;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-28 数据输入映射表（nf-input-mapping/1）Studio 页：映射预设列表/source→target 表/版本/digest →
/// 映射草稿校验与保存（需确认）→ 选预设预览/应用 CSV/JSON（V6-22 同一校验/digest；错列带 source/target/path/fix/suggestion；
/// 模板默认映射可见可覆盖）→ 生产单输入映射档案归档/复核（draft；旧单不变）。
/// 不在 C# 另造 schema/摘要/校验规则：全部经 MappingService 走同一 Rust 核心 op，与 CLI/MCP 同 digest。
/// 键盘可达（Tab/Enter：列表回车加载/加载详情）、AutomationProperties.Name、LiveSetting 读屏；状态/错误用文字表达、不只颜色。
/// UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// A-02：JSON 读面全部经 Domain/Mapping 的 typed view model/parser/text；页面不碰 JSON 节点，草稿与生产单原文
/// 只由 MappingDraftPayload / MappingOrderPayload 原样交给既有 MappingService。
/// 旧错列问题行字段锚点：source_column / target_column / fix / suggestion（MappingText.IssueLine 输出）。
/// </summary>
public sealed partial class MappingPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private MappingPageViewModel? _vm;
    private bool _loading;

    public MappingPage()
    {
        InitializeComponent();
    }

    private static int? IntOf(string? s)
    {
        if (string.IsNullOrWhiteSpace(s)) return null;
        return int.TryParse(s.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out var v) && v >= 1 ? v : null;
    }

    private static string Comp(ComboBox cb)
    {
        if (cb.SelectedItem is ComboBoxItem it) return it.Content?.ToString() ?? "";
        return cb.SelectedItem?.ToString() ?? "";
    }

    private void SetStatus(string s) => StatusText.Text = s;

    private void ShowIssues(ListView lv, IReadOnlyList<MappingIssueView>? issues)
    {
        lv.Items.Clear();
        if (issues is null) return;
        foreach (var it in issues) lv.Items.Add(MappingText.IssueLine(it));
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _vm = _svc.Mappings is { } mappings ? new MappingPageViewModel(mappings) : null;
        RootText.Text = UxText.Format("UxCode_Mapping_RootTextFormat",
            _vm?.Root ?? UxText.Get("UxCode_Mapping_RootNotReady"));
        if (_vm is null)
        {
            SetStatus(UxText.Format("UxCode_Mapping_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Mapping_RetryLater")));
            return;
        }
        MappingJsonBox.Text = UxText.Get("UxCode_Mapping_SampleJson");
        SetStatus(UxText.Get("UxCode_Mapping_ReadyHint"));
        RefreshList();
    }

    private void RefreshList()
    {
        if (_vm is null && _svc.Mappings is { } mappings) _vm = new MappingPageViewModel(mappings);
        if (_vm is null) return;
        _loading = true;
        MappingList.Items.Clear();
        var call = _vm.List();
        if (call.Value is { } view)
        {
            foreach (var m in view.Rows) MappingList.Items.Add(MappingText.ListRow(m));
            SetStatus(MappingText.ListStatus(view.Count));
        }
        else
        {
            ErrorText.Text = Err(call.Response);
        }
        _loading = false;
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshList();

    private string SelectedMappingId()
    {
        var typed = MappingIdBox.Text.Trim();
        if (typed.Length > 0) return typed;
        var line = (MappingList.SelectedItem?.ToString() ?? "").Trim();
        return line.Length == 0 ? "" : line.Split(' ')[0].Split('@')[0];
    }

    private void OnMappingSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_loading) return;
        var line = MappingList.SelectedItem?.ToString() ?? "";
        if (line.Length == 0) return;
        var head = line.Split(' ')[0];
        var at = head.IndexOf('@');
        if (at > 0)
        {
            MappingIdBox.Text = head.Substring(0, at);
            MappingVersionBox.Text = head.Substring(at + 1);
            LoadShow();
        }
    }

    private void OnMappingKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadShow();
    }

    private void OnShow(object sender, RoutedEventArgs e) => LoadShow();

    private readonly LocalDrafts _mappingDrafts = new();

    private void LoadShow()
    {
        if (_vm is null && _svc.Mappings is { } mappings) _vm = new MappingPageViewModel(mappings);
        if (_vm is null) return;
        var id = SelectedMappingId();
        if (id.Length == 0) { SetStatus(UxText.Get("UxCode_Mapping_SelectMappingFirst")); return; }
        var call = _vm.Show(id, IntOf(MappingVersionBox.Text));
        if (call.Value is { Found: true } r)
        {
            MappingDetailText.Text = MappingText.ShowDetail(r);
            DigestText.Text = MappingText.ShowDigest(r);
            _mappingDrafts.Leave();
            MappingJsonBox.Text = r.MappingJson ?? "";
            var restored = _mappingDrafts.Enter(id + "@" + MappingVersionBox.Text, MappingJsonBox);
            ShowIssues(IssueList, r.Issues);
            SetStatus(restored ? UxText.Get("UxCode_Polish_Draft") : UxText.Get("UxCode_Mapping_LoadedDetail"));
        }
        else if (call.Response.Ok && call.Value is { Found: false } nf)
        {
            MappingDetailText.Text = MappingText.NotFound(id, nf);
            SetStatus(UxText.Get("UxCode_Mapping_NotFound"));
        }
        else
        {
            ErrorText.Text = Err(call.Response);
            ShowIssues(IssueList, call.Issues);
        }
    }

    private MappingDraftPayload? ParseDraft(out string error)
    {
        return MappingDraftPayload.Parse(MappingJsonBox.Text, out error);
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (_vm is null && _svc.Mappings is { } mappings) _vm = new MappingPageViewModel(mappings);
        if (_vm is null) return;
        var draft = ParseDraft(out var perr);
        if (draft is null) { ErrorText.Text = perr; return; }
        var call = _vm.Validate(draft);
        if (call.Value is { } v)
        {
            ShowIssues(IssueList, v.Issues);
            DigestText.Text = MappingText.ValidateDigest(v);
            SetStatus(MappingText.ValidateStatus(v));
        }
        else
        {
            ErrorText.Text = Err(call.Response);
        }
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_vm is null && _svc.Mappings is { } mappings) _vm = new MappingPageViewModel(mappings);
        if (_vm is null) return;
        var draft = ParseDraft(out var perr);
        if (draft is null) { ErrorText.Text = perr; return; }
        var call = _vm.Save(draft, ConfirmCheck.IsChecked == true);
        if (call.Value is { } r)
        {
            DigestText.Text = MappingText.SaveDigest(r);
            _mappingDrafts.Accept();
            SetStatus(UxText.Get("UxCode_Mapping_SavedStatus"));
            ShowIssues(IssueList, r.Issues);
            RefreshList();
        }
        else
        {
            ErrorText.Text = Err(call.Response);
            ShowIssues(IssueList, call.Issues);
            SetStatus(UxText.Get("UxCode_Mapping_SaveRejectedStatus"));
        }
    }

    private void RenderPreview(MappingCall<MappingPreviewView> call)
    {
        if (call.Value is { } r)
        {
            ShowIssues(IssueList, r.Issues);
            DigestText.Text = MappingText.PreviewDigest(r);
            OutputText.Text = MappingText.PreviewOutput(r);
            SetStatus(MappingText.PreviewStatus(r));
        }
        else
        {
            ErrorText.Text = Err(call.Response);
        }
    }

    private string SourceName()
    {
        var sn = SourceNameBox.Text.Trim();
        return sn.Length > 0 ? sn : "data." + Comp(FormatBox);
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        if (_vm is null && _svc.Mappings is { } mappings) _vm = new MappingPageViewModel(mappings);
        if (_vm is null) return;
        var call = _vm.Preview(DataTextBox.Text, Comp(FormatBox), SourceName(), SelectedMappingId(),
            IntOf(MappingVersionBox.Text), SlotBox.Text.Trim(), DefaultMappingIdBox.Text.Trim(), IntOf(DefaultMappingVersionBox.Text));
        RenderPreview(call);
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (_vm is null && _svc.Mappings is { } mappings) _vm = new MappingPageViewModel(mappings);
        if (_vm is null) return;
        var call = _vm.Apply(DataTextBox.Text, Comp(FormatBox), SourceName(), SlotBox.Text.Trim(),
            SelectedMappingId(), IntOf(MappingVersionBox.Text), DefaultMappingIdBox.Text.Trim(),
            IntOf(DefaultMappingVersionBox.Text), ConfirmCheck.IsChecked == true);
        if (call.Response.Ok)
        {
            RenderPreview(call);
            SetStatus(UxText.Get("UxCode_Mapping_AppliedStatus"));
        }
        else
        {
            ErrorText.Text = Err(call.Response);
            if (call.HasResult) RenderPreview(call);
            SetStatus(UxText.Get("UxCode_Mapping_ApplyFailedStatus"));
        }
    }

    private (string path, MappingOrderPayload? order, string raw) ReadOrder()
    {
        var id = OrderIdBox.Text.Trim();
        if (id.Length == 0) { SetStatus(UxText.Get("UxCode_Mapping_OrderIdRequired")); return ("", null, ""); }
        if (!id.StartsWith("po_", StringComparison.Ordinal) || id.Contains('.') || id.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) // SR-08：禁止 .. 穿越
        { SetStatus(UxText.Get("UxCode_Mapping_OrderIdInvalid")); return ("", null, ""); }
        var root = _vm?.Root ?? "";
        var path = Path.Combine(root, "orders", id + ".json");
        if (!File.Exists(path)) { SetStatus(UxText.Format("UxCode_Mapping_OrderNotFoundFormat", path)); return (path, null, ""); }
        try
        {
            var raw = File.ReadAllText(path);
            return (path, MappingOrderPayload.Parse(raw), raw);
        }
        catch (Exception ex)
        {
            ErrorText.Text = UxText.Format("UxCode_Mapping_ReadOrderFailedFormat", ex.Message);
            return (path, null, "");
        }
    }

    private void OnArchive(object sender, RoutedEventArgs e)
    {
        try { ArchiveMapping(); }
        catch (Exception ex) { App.ReportUiException(ex, "Mapping.Archive"); }
        finally { ConfirmCheck.IsChecked = false; }
    }

    private void ArchiveMapping()
    {
        if (_vm is null && _svc.Mappings is { } mappings) _vm = new MappingPageViewModel(mappings);
        if (_vm is null) return;
        var (path, order, raw) = ReadOrder();
        if (order is null) return;
        var call = _vm.Archive(order, SelectedMappingId(), IntOf(MappingVersionBox.Text), SlotBox.Text.Trim(),
            DatasetIdBox.Text.Trim(), ConfirmCheck.IsChecked == true);
        if (call.Value is { } r)
        {
            using var orderLock = OrderFileLock.TryAcquire(Path.GetDirectoryName(path).Require(), Path.GetFileNameWithoutExtension(path), out _);
            // SR-22：只有订单文件仍是刚读取的版本才原子写回，否则报告冲突不覆盖。
            if (orderLock is null || !AtomicFile.WriteAllTextIfUnchanged(path, raw, r.UpdatedOrderJson))
            {
                ErrorText.Text = UxText.Get("UxCode_Mapping_OrderModifiedError");
                SetStatus(UxText.Get("UxCode_Mapping_ArchiveConflictStatus"));
                return;
            }
            DigestText.Text = MappingText.ArchiveDigest(r);
            OrderText.Text = MappingText.ArchiveOrderText(r);
            SetStatus(UxText.Get("UxCode_Mapping_ArchivedStatus"));
        }
        else
        {
            ErrorText.Text = Err(call.Response);
            ShowIssues(IssueList, call.Issues);
        }
    }

    private void OnOrderView(object sender, RoutedEventArgs e)
    {
        if (_vm is null && _svc.Mappings is { } mappings) _vm = new MappingPageViewModel(mappings);
        if (_vm is null) return;
        var (_path, order, _raw) = ReadOrder();
        if (order is null) return;
        var call = _vm.OrderView(order);
        if (call.Value is { } r)
        {
            ShowIssues(IssueList, r.Issues);
            OrderText.Text = MappingText.OrderViewOutput(r);
            SetStatus(MappingText.OrderViewStatus(r));
        }
        else
        {
            ErrorText.Text = Err(call.Response);
        }
    }
}
