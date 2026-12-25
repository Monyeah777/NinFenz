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
        RootText.Text = "数据根：" + (_vm?.Root ?? "(未就绪)") +
            " · 预设 <root>/input-mappings/<id>@<version>.json（历史）+ <id>.json（最新）；数据集 datasets/<id>.json 的 input_mapping；生产单 orders/<po_id>.json 的 input_mappings。只读本地、不联网。";
        if (_vm is null)
        {
            SetStatus("输入映射服务未就绪：" + (_svc.Error ?? "请稍后重试"));
            return;
        }
        MappingJsonBox.Text = "{\"schema\":\"nf-input-mapping/1\",\"id\":\"map_sales_zh\",\"name\":\"销售中文表头预设\",\"version\":1,\"contract_id\":\"sales_contract\",\"contract_version\":\"1.0.0\",\"format\":\"csv\",\"columns\":[{\"source\":\"订单编号\",\"target\":\"order_id\"},{\"source\":\"地区\",\"target\":\"region\"},{\"source\":\"金额(元)\",\"target\":\"amount\"}],\"extra_columns\":\"error\"}";
        SetStatus("就绪：刷新列表 → 选预设「查看详情」→ 贴入源数据「预览」看映射表/digest/错列提示 → 勾确认「应用并导入」→ 订单档案归档/复核。");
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

    private void LoadShow()
    {
        if (_vm is null && _svc.Mappings is { } mappings) _vm = new MappingPageViewModel(mappings);
        if (_vm is null) return;
        var id = SelectedMappingId();
        if (id.Length == 0) { SetStatus("请先选预设或填 mapping id"); return; }
        var call = _vm.Show(id, IntOf(MappingVersionBox.Text));
        if (call.Value is { Found: true } r)
        {
            MappingDetailText.Text = MappingText.ShowDetail(r);
            DigestText.Text = MappingText.ShowDigest(r);
            if (r.MappingJson is not null) MappingJsonBox.Text = r.MappingJson;
            ShowIssues(IssueList, r.Issues);
            SetStatus("已加载预设详情（只读）");
        }
        else if (call.Response.Ok && call.Value is { Found: false } nf)
        {
            MappingDetailText.Text = MappingText.NotFound(id, nf);
            SetStatus("未找到预设");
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
            SetStatus("已保存映射预设（旧版本保留可查；改映射要升版本）");
            ShowIssues(IssueList, r.Issues);
            RefreshList();
        }
        else
        {
            ErrorText.Text = Err(call.Response);
            ShowIssues(IssueList, call.Issues);
            SetStatus("保存被拒（缺确认/版本冲突/契约不符等），零副作用");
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
            SetStatus("已应用映射并导入数据集；映射快照/digest 已归档到 dataset.input_mapping（改映射不改旧 dataset）");
        }
        else
        {
            ErrorText.Text = Err(call.Response);
            if (call.HasResult) RenderPreview(call);
            SetStatus("应用失败：未产生成功 dataset（错列/类型错/缺确认等），见问题列表");
        }
    }

    private (string path, MappingOrderPayload? order, string raw) ReadOrder()
    {
        var id = OrderIdBox.Text.Trim();
        if (id.Length == 0) { SetStatus("请先填生产单 id（po_...）"); return ("", null, ""); }
        if (!id.StartsWith("po_", StringComparison.Ordinal) || id.IndexOfAny(new[] { '/', '\\', '.' }) >= 0) // SR-08：禁止 .. 穿越
        { SetStatus("生产单 id 不合法（必须 po_ 开头，不能含 / \\ .）"); return ("", null, ""); }
        var root = _vm?.Root ?? "";
        var path = Path.Combine(root, "orders", id + ".json");
        if (!File.Exists(path)) { SetStatus("生产单不存在：" + path); return (path, null, ""); }
        try
        {
            var raw = File.ReadAllText(path);
            return (path, MappingOrderPayload.Parse(raw), raw);
        }
        catch (Exception ex)
        {
            ErrorText.Text = "读取生产单失败：" + ex.Message;
            return (path, null, "");
        }
    }

    private void OnArchive(object sender, RoutedEventArgs e)
    {
        if (_vm is null && _svc.Mappings is { } mappings) _vm = new MappingPageViewModel(mappings);
        if (_vm is null) return;
        var (path, order, raw) = ReadOrder();
        if (order is null) return;
        var call = _vm.Archive(order, SelectedMappingId(), IntOf(MappingVersionBox.Text), SlotBox.Text.Trim(),
            DatasetIdBox.Text.Trim(), ConfirmCheck.IsChecked == true);
        if (call.Value is { } r)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path).Require());
            // SR-22：只有订单文件仍是刚读取的版本才原子写回，否则报告冲突不覆盖。
            if (!AtomicFile.WriteAllTextIfUnchanged(path, raw, r.UpdatedOrderJson))
            {
                ErrorText.Text = "生产单已被其他窗口或进程修改；归档未写回，请重新加载";
                SetStatus("归档写回冲突：未覆盖他人的更新");
                return;
            }
            DigestText.Text = MappingText.ArchiveDigest(r);
            OrderText.Text = MappingText.ArchiveOrderText(r);
            SetStatus("已归档映射快照到生产单 input_mappings（仅 draft；旧单不变）");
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
