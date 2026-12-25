using System.Globalization;
using System.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Dataset;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-22 数据槽位（Dataset Slot）Studio 页：列契约编辑/校验/保存 → CSV/JSON 导入/校验（错误定位到列/行/path/fix）→
/// 槽位（声明契约+当前 dataset digest）→ 正文/表格/图表绑定（按列名/行键/范围/角色类型；不按位置/不执行模板表达式）→
/// 换数据预览/应用（同 schema + 绑定通过才可换；异 schema 定位到列）→ 重装配 output_digest / 对比旧 dataset → 产物保存 → 清单 digest。
/// 不在 C# 另造规则：全部经 DatasetService 走同一 Rust 核心 op，与 CLI/MCP 同 dataset_digest/rows_digest/schema_digest/issues。
/// A-02：读/展示/操作路径全部经 Domain/Dataset 的 typed view model；页面不碰 JSON 节点。
/// 键盘可达（Tab/Enter：列表回车加载、按钮可聚焦）、AutomationProperties.Name、LiveSetting 读屏；状态以文字表达、不只颜色。
/// UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// </summary>
public sealed partial class DatasetPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private DatasetPageViewModel? _vm;
    private bool _loading;

    public DatasetPage()
    {
        InitializeComponent();
    }

    private static string Comp(ComboBox cb)
    {
        if (cb.SelectedItem is ComboBoxItem it) return it.Content?.ToString() ?? "";
        return cb.SelectedItem?.ToString() ?? "";
    }

    private static void SelectComp(ComboBox cb, string value)
    {
        for (var i = 0; i < cb.Items.Count; i++)
        {
            var text = cb.Items[i] is ComboBoxItem it ? it.Content?.ToString() ?? "" : cb.Items[i]?.ToString() ?? "";
            if (string.Equals(text, value, StringComparison.Ordinal)) { cb.SelectedIndex = i; return; }
        }
    }

    private static string FirstToken(string? line)
    {
        var s = (line ?? "").Trim();
        if (s.Length == 0) return "";
        return s.Split(' ')[0].Trim();
    }

    private static string SelectedId(ListView lv) => FirstToken(lv.SelectedItem?.ToString());

    private void SetStatus(string s) => StatusText.Text = s;

    private void ShowIssues(ListView lv, IReadOnlyList<DatasetIssue>? issues)
    {
        lv.Items.Clear();
        if (issues is null) return;
        foreach (var it in issues) lv.Items.Add(DatasetText.IssueLine(it));
    }

    private string CurrentSlot()
    {
        var sel = FirstToken(SlotList.SelectedItem?.ToString());
        if (sel.Length > 0) return sel;
        return DataSlotBox.Text.Trim();
    }

    private static string ResolvedText(DatasetResolvedView? resolved) => DatasetText.ResolvedText(resolved);

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.Datasets?.Root ?? "(未就绪)") +
            " · 契约 <root>/dataset-contracts/<id>/<version>.json；数据集 <root>/datasets/<id>.json；槽位 <root>/dataset-slots/<slot>.json；绑定 <root>/dataset-bindings/<id>.json；产物 <root>/dataset-outputs/<output_digest>.json。只读本地、不联网。";
        LinksText.Text = "互操作：列类型词表与 V6-21 对象类型同族（string/integer/number/boolean/enum，+date）；V6-19 nf refs who-uses 可查数据集/槽位被谁用；" +
            "V6-16 运行锁 / V6-10 复现包 / V6-05 can-build 的清单应携带 dataset_digest + schema_digest + rows_digest（无则 n/a）；CLI nf dataset … 与 MCP 同 digest。";
        ContractColumnsBox.Text = "region:string:required\nmonth:date:required\namount:number:required:min=0\nnote:string";
        ContractIdBox.Text = "sales_contract";
        ContractTitleBox.Text = "销售明细";
        ContractVersionBox.Text = "1.0.0";
        ContractPrimaryKeyBox.Text = "region,month";
        DataSlotBox.Text = "sales";
        BindingIdBox.Text = "sales_text";
        BindingRefBox.Text = "body:paragraph.2";
        BindingColumnsBox.Text = "region,month,amount";
        BindingTemplateBox.Text = "{region} {month}: {amount}";
        BindingXBox.Text = "region";
        BindingYBox.Text = "amount";
        _vm = null;
        if (_svc.Datasets is null)
        {
            SetStatus("数据槽位服务未就绪：" + (_svc.Error ?? "请稍后重试"));
            return;
        }
        _vm = new DatasetPageViewModel(_svc.Datasets);
        SetStatus("就绪：先「验证契约/保存契约」→ 贴入 CSV/JSON「校验数据/导入」→ 选数据集「保存槽位」→ 填绑定「校验并预览/保存绑定」→ 选新数据集「换数据预览/应用」→「重装配」「保存产物」「生成清单」。");
        RefreshContracts();
        RefreshDatasets();
        RefreshSlots();
        RefreshBindings();
    }

    // ------------------------------------------------------------ contracts

    private void RefreshContracts()
    {
        if (_vm is null) return;
        _loading = true;
        ContractList.Items.Clear();
        var res = _vm.ContractList();
        if (res.Value is { } r)
        {
            foreach (var c in r.Contracts) ContractList.Items.Add(DatasetText.ContractLine(c));
            SetStatus("契约列表：count=" + r.Contracts.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
        _loading = false;
    }

    private void OnRefreshContracts(object sender, RoutedEventArgs e)
    {
        if (_svc.Datasets is null) return;
        RefreshContracts();
    }

    private void OnContractKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadSelectedContract();
    }

    private void OnContractSelected(object sender, SelectionChangedEventArgs e)
    {
        if (!_loading) LoadSelectedContract();
    }

    private void LoadSelectedContract()
    {
        if (_vm is null) return;
        var token = SelectedId(ContractList);
        if (token.Length == 0) return;
        var bits = token.Split('@');
        var id = bits[0];
        var ver = bits.Length > 1 ? bits[1] : null;
        var res = _vm.ContractShow(id, ver);
        if (res.Value is not { Found: true, Contract: { } c } show)
        {
            ErrorText.Text = res.Value is not null ? "未找到契约 " + id : Err(res.Response);
            return;
        }
        _loading = true;
        ContractIdBox.Text = c.Id ?? "";
        ContractTitleBox.Text = c.Title ?? "";
        ContractVersionBox.Text = c.Version ?? "";
        ContractPrimaryKeyBox.Text = DatasetText.PrimaryKeyText(c);
        ContractColumnsBox.Text = DatasetText.ContractColumnsText(c);
        _loading = false;
        ContractDigestText.Text = DatasetText.ContractShowDigestText(show);
        ShowIssues(ContractIssueList, show.Issues);
        SetStatus("已加载契约 " + id + "@" + (ver ?? "") + "；修改后可「校验契约」或勾选确认后「保存契约」。");
    }

    private void OnNewContract(object sender, RoutedEventArgs e)
    {
        _loading = true;
        ContractIdBox.Text = "sales_contract";
        ContractTitleBox.Text = "销售明细";
        ContractVersionBox.Text = "1.0.0";
        ContractPrimaryKeyBox.Text = "region,month";
        ContractColumnsBox.Text = "region:string:required\nmonth:date:required\namount:number:required:min=0\nnote:string";
        ContractDigestText.Text = "";
        ContractIssueList.Items.Clear();
        _loading = false;
        SetStatus("新建契约草稿：填 id/标题/版本/列定义（每行 name:type…）/主键；校验通过后再保存。");
    }

    private DatasetContractDraft BuildContractDraft() =>
        DatasetDraftBuilder.Contract(ContractIdBox.Text, ContractTitleBox.Text, ContractVersionBox.Text, ContractColumnsBox.Text, ContractPrimaryKeyBox.Text);

    private void OnValidateContract(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        try
        {
            var draft = BuildContractDraft();
            var res = _vm.ContractValidate(draft);
            if (res.Value is { } r)
            {
                ContractDigestText.Text = DatasetText.ContractCheckDigestText(r);
                ShowIssues(ContractIssueList, r.Issues);
                SetStatus(r.Valid ? "契约草稿合法：可勾选确认后保存。" : "契约草稿有问题：看下方逐条 path/column/fix。");
                ErrorText.Text = "";
            }
            else
            {
                ErrorText.Text = Err(res.Response);
            }
        }
        catch (FormatException ex)
        {
            ErrorText.Text = "列定义格式错误：" + ex.Message;
        }
    }

    private void OnSaveContract(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        try
        {
            var confirm = ConfirmCheck.IsChecked == true;
            if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才保存契约；缺省零写入。"; return; }
            var draft = BuildContractDraft();
            var res = _vm.ContractRegister(draft, confirm);
            if (res.Value is { } r && res.Response.Ok)
            {
                ContractDigestText.Text = "contract_digest=" + (r.ContractDigest ?? "") + " · schema_digest=" + (r.SchemaDigest ?? "") +
                    " · already=" + (r.Already ? "true" : "false") + " · path=" + (r.Path ?? "");
                ErrorText.Text = "";
                SetStatus("已保存契约 " + (r.Id ?? "") + "@" + (r.Version ?? "") + "（already=" + (r.Already ? "true" : "false") + "）");
                RefreshContracts();
                return;
            }
            ErrorText.Text = Err(res.Response);
            ShowIssues(ContractIssueList, res.Value?.Issues);
        }
        catch (FormatException ex)
        {
            ErrorText.Text = "列定义格式错误：" + ex.Message;
        }
    }

    // ------------------------------------------------------------ data

    private (string text, string name) ReadDataSource()
    {
        var path = DataFileBox.Text.Trim();
        var fmt = Comp(DataFormatBox);
        if (fmt.Length == 0) fmt = "csv";
        var name = path.Length > 0 ? System.IO.Path.GetFileName(path) : "dataset." + fmt;
        if (DataTextBox.Text.Length > 0) return (DataTextBox.Text, name);
        if (path.Length > 0 && System.IO.File.Exists(path))
        {
            var text = System.IO.File.ReadAllText(path, Encoding.UTF8);
            DataTextBox.Text = text;
            return (text, name);
        }
        return (DataTextBox.Text, name);
    }

    private void OnBrowseData(object sender, RoutedEventArgs e)
    {
        var path = DataFileBox.Text.Trim();
        if (path.Length == 0) { ErrorText.Text = "先在「源文件路径」填入本地 CSV/JSON 路径，再点「读取路径源文件」。"; return; }
        try
        {
            DataTextBox.Text = System.IO.File.ReadAllText(path, Encoding.UTF8);
            SelectComp(DataFormatBox, path.EndsWith(".json", StringComparison.OrdinalIgnoreCase) ? "json" : "csv");
            ErrorText.Text = "";
            SetStatus("已读取源文件 " + System.IO.Path.GetFileName(path) + "（" + DataTextBox.Text.Length + " 字符）；点「校验数据」按契约校验。");
        }
        catch (Exception ex)
        {
            ErrorText.Text = "读取源文件失败：" + ex.Message;
        }
    }

    private void OnValidateData(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        try
        {
            var (text, name) = ReadDataSource();
            var fmt = Comp(DataFormatBox);
            if (fmt.Length == 0) fmt = "csv";
            var slot = string.IsNullOrWhiteSpace(DataSlotBox.Text) ? null : DataSlotBox.Text.Trim();
            DatasetCall<DatasetDataCheckView> res;
            try
            {
                res = _vm.ValidateDataWithDraft(BuildContractDraft(), text, fmt, name, slot);
            }
            catch (FormatException)
            {
                res = _vm.ValidateData(ContractIdBox.Text.Trim(), text, fmt, name, slot, ContractVersionBox.Text.Trim());
            }
            if (res.Value is { } r)
            {
                DatasetDigestText.Text = DatasetText.DataCheckDigestText(r);
                ShowIssues(DatasetIssueList, r.Issues);
                if (r.Valid) { ErrorText.Text = ""; SetStatus("数据校验通过：可勾选确认后「导入并保存数据集」。" + (r.FormulaRiskCount == 0 ? "" : " 有公式风险单元格：仅按文本处理、不执行。")); }
                else { ErrorText.Text = "数据不符合契约：看下方逐条列/行/path/fix（已有 " + DatasetText.Num(r.IssueCount) + " 条问题）。"; SetStatus("数据校验未通过（不产出 dataset）。"); }
            }
            else
            {
                ErrorText.Text = Err(res.Response);
            }
        }
        catch (Exception ex)
        {
            ErrorText.Text = "校验数据失败：" + ex.Message;
        }
    }

    private void OnImport(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才导入落盘；缺省零写入。"; return; }
        try
        {
            var (text, name) = ReadDataSource();
            var fmt = Comp(DataFormatBox);
            if (fmt.Length == 0) fmt = "csv";
            var res = _vm.Import(ContractIdBox.Text.Trim(), text, fmt, name, DataSlotBox.Text.Trim(), confirm);
            if (res.Value is { } r && res.Response.Ok)
            {
                DatasetDigestText.Text = DatasetText.ImportDigestText(r);
                ErrorText.Text = "";
                SetStatus("已导入 " + (r.Id ?? "") + " 到槽位 " + (r.Slot ?? "") + "；用「换数据预览」验证同 schema 替换与绑定。");
                RefreshDatasets();
                RefreshSlots();
            }
            else
            {
                ErrorText.Text = Err(res.Response);
                ShowIssues(DatasetIssueList, res.Value?.Issues);
                SetStatus("导入被拒绝（未落盘）：数据不合契约，定位到列/行。");
            }
        }
        catch (Exception ex)
        {
            ErrorText.Text = "导入失败：" + ex.Message;
        }
    }

    private void RefreshDatasets()
    {
        if (_vm is null) return;
        _loading = true;
        DatasetList.Items.Clear();
        var res = _vm.DatasetList();
        if (res.Value is { } r)
        {
            foreach (var d in r.Datasets) DatasetList.Items.Add(DatasetText.DatasetLine(d));
            SetStatus("数据集列表：count=" + r.Datasets.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
        _loading = false;
    }

    private void OnRefreshDatasets(object sender, RoutedEventArgs e) => RefreshDatasets();

    private void OnDatasetKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadSelectedDataset();
    }

    private void OnDatasetSelected(object sender, SelectionChangedEventArgs e)
    {
        if (!_loading) LoadSelectedDataset();
    }

    private void LoadSelectedDataset()
    {
        if (_vm is null) return;
        var id = SelectedId(DatasetList);
        if (id.Length == 0) return;
        var res = _vm.DatasetShow(id);
        if (res.Value is not { Found: true, Dataset: { } ds } show)
        {
            ErrorText.Text = res.Value is not null ? "未找到数据集 " + id : Err(res.Response);
            return;
        }
        DatasetDigestText.Text = DatasetText.DatasetShowDigestText(show, ds);
        ShowIssues(DatasetIssueList, show.Verify?.Issues ?? show.Issues);
        if (string.IsNullOrWhiteSpace(SwapDatasetBox.Text)) SwapDatasetBox.Text = id;
        SetStatus("已加载数据集 " + id + "；点「复核摘要 verify」复算 digest，或把它填进「换数据目标数据集 id」做同 schema 换数据。");
    }

    private void OnVerifyDataset(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var id = SelectedId(DatasetList);
        if (id.Length == 0) { ErrorText.Text = "先在数据集列表选中一个数据集（或点「刷新数据集列表」）。"; return; }
        var res = _vm.DatasetVerify(id);
        if (res.Value is { } r)
        {
            DatasetDigestText.Text = DatasetText.VerifyDigestText(r);
            ShowIssues(DatasetIssueList, r.Issues);
            SetStatus(r.Verdict == "pass" ? "verify 通过：rows/dataset/contract/schema/id 摘要全部复算一致。" :
                (r.Verdict == "stale" ? "verify=stale：源字节已变；旧数据集不当作新数据（重新导入）。" : "verify=failed：看 issues 定位问题。"));
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
    }

    // ------------------------------------------------------------ slots

    private void RefreshSlots()
    {
        if (_vm is null) return;
        _loading = true;
        SlotList.Items.Clear();
        var res = _vm.SlotList();
        if (res.Value is { } r)
        {
            foreach (var s in r.Slots) SlotList.Items.Add(DatasetText.SlotLine(s));
            SetStatus("槽位列表：count=" + r.Slots.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
        _loading = false;
    }

    private void OnRefreshSlots(object sender, RoutedEventArgs e) => RefreshSlots();

    private void OnSlotKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadSelectedSlot();
    }

    private void OnSlotSelected(object sender, SelectionChangedEventArgs e)
    {
        if (!_loading) LoadSelectedSlot();
    }

    private void LoadSelectedSlot()
    {
        if (_vm is null) return;
        var slot = SelectedId(SlotList);
        if (slot.Length == 0) return;
        var res = _vm.SlotShow(slot);
        if (res.Value is not { Found: true, Slot: { } s } show)
        {
            ErrorText.Text = res.Value is not null ? "未找到槽位 " + slot : Err(res.Response);
            return;
        }
        SlotShowText.Text = DatasetText.SlotShowText(show);
        SlotDatasetBox.Text = s.DatasetId ?? "";
        SlotTitleBox.Text = s.Title ?? "";
        if (string.IsNullOrWhiteSpace(DataSlotBox.Text)) DataSlotBox.Text = s.Id ?? "";
        if (string.IsNullOrWhiteSpace(SwapDatasetBox.Text) && (s.DatasetId ?? "").Length > 0) SwapDatasetBox.Text = s.DatasetId ?? "";
        SetStatus("已加载槽位 " + slot + "；可改标题/指向数据集（须同契约）并「保存槽位」，或选新数据集「换数据预览」。");
    }

    private void OnSlotSave(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才保存槽位；缺省零写入。"; return; }
        var slot = string.IsNullOrWhiteSpace(DataSlotBox.Text) ? FirstToken(SlotList.SelectedItem?.ToString()) : DataSlotBox.Text.Trim();
        if (slot.Length == 0) { ErrorText.Text = "先在「槽位 id」填入槽位名（如 sales）。"; return; }
        var dsId = string.IsNullOrWhiteSpace(SlotDatasetBox.Text) ? null : SlotDatasetBox.Text.Trim();
        var res = _vm.SlotSave(slot, ContractIdBox.Text.Trim(), dsId, confirm,
            string.IsNullOrWhiteSpace(ContractVersionBox.Text) ? null : ContractVersionBox.Text.Trim(),
            string.IsNullOrWhiteSpace(SlotTitleBox.Text) ? null : SlotTitleBox.Text.Trim());
        if (res.Value is { } r && res.Response.Ok)
        {
            ErrorText.Text = "";
            SetStatus("已保存槽位 " + (r.Slot ?? "") + "（already=" + (r.Already ? "true" : "false") + "）· schema_digest=" + (r.SchemaDigest ?? "") + " · dataset_digest=" + (r.DatasetDigest ?? ""));
            RefreshSlots();
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
    }

    // ------------------------------------------------------------ bindings

    private void RefreshBindings()
    {
        if (_vm is null) return;
        _loading = true;
        BindingList.Items.Clear();
        var res = _vm.BindingList();
        if (res.Value is { } r)
        {
            foreach (var b in r.Bindings) BindingList.Items.Add(DatasetText.BindingLine(b));
            SetStatus("绑定列表：count=" + r.Bindings.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
        _loading = false;
    }

    private void OnRefreshBindings(object sender, RoutedEventArgs e) => RefreshBindings();

    private void OnBindingKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadSelectedBinding();
    }

    private void OnBindingSelected(object sender, SelectionChangedEventArgs e)
    {
        if (!_loading) LoadSelectedBinding();
    }

    private void OnNewBinding(object sender, RoutedEventArgs e)
    {
        _loading = true;
        BindingIdBox.Text = "sales_text";
        SelectComp(BindingKindBox, "text");
        BindingRefBox.Text = "body:paragraph.2";
        BindingColumnsBox.Text = "region,month,amount";
        SelectComp(BindingRowsModeBox, "all");
        BindingRowsValueBox.Text = "";
        BindingTemplateBox.Text = "{region} {month}: {amount}";
        BindingXBox.Text = "";
        BindingYBox.Text = "";
        BindingSeriesBox.Text = "";
        BindingLabelBox.Text = "";
        BindingDigestText.Text = "";
        BindingPreviewText.Text = "";
        BindingIssueList.Items.Clear();
        _loading = false;
        SetStatus("新建绑定草稿：id/slot(=当前槽位)/target(kind,ref)/scope.columns/rows.mode 参数/模板或 roles → 「校验并预览绑定」。");
    }

    private void LoadSelectedBinding()
    {
        if (_vm is null) return;
        var id = SelectedId(BindingList);
        if (id.Length == 0) return;
        var res = _vm.BindingShow(id);
        if (res.Value is not { Found: true, Binding: { } b } show)
        {
            ErrorText.Text = res.Value is not null ? "未找到绑定 " + id : Err(res.Response);
            return;
        }
        _loading = true;
        BindingIdBox.Text = b.Id ?? "";
        if (b.Target is { } t) { SelectComp(BindingKindBox, t.Kind ?? ""); BindingRefBox.Text = t.Ref ?? ""; }
        if (b.Scope is { } sc)
        {
            BindingColumnsBox.Text = DatasetText.JoinArray(sc.Columns);
            if (sc.Rows is { } rows)
            {
                SelectComp(BindingRowsModeBox, rows.Mode ?? "");
                BindingRowsValueBox.Text = DatasetText.RowsValueText(rows);
            }
        }
        BindingTemplateBox.Text = b.Template ?? "";
        if (b.Roles is { } roles)
        {
            BindingXBox.Text = DatasetText.NodeText(roles.X);
            BindingYBox.Text = DatasetText.JoinArray(roles.Y);
            BindingSeriesBox.Text = DatasetText.NodeText(roles.Series);
            BindingLabelBox.Text = DatasetText.NodeText(roles.Label);
        }
        else
        {
            BindingXBox.Text = "";
            BindingYBox.Text = "";
            BindingSeriesBox.Text = "";
            BindingLabelBox.Text = "";
        }
        BindingDigestText.Text = "binding_digest=" + (b.BindingDigest ?? "");
        BindingPreviewText.Text = b.SampleRendering is { } sr ? ResolvedText(sr) : "";
        ShowIssues(BindingIssueList, show.Issues);
        _loading = false;
        SetStatus("已加载绑定 " + id + "；修改后可「校验并预览绑定」或勾选确认后「保存绑定（新 id 或同 digest 幂等）」。");
    }

    private DatasetBindingDraft BuildBindingDraft() =>
        DatasetDraftBuilder.Binding(new DatasetBindingForm(
            BindingIdBox.Text.Trim(), CurrentSlot(), Comp(BindingKindBox), BindingRefBox.Text.Trim(),
            BindingColumnsBox.Text, Comp(BindingRowsModeBox), BindingRowsValueBox.Text.Trim(), BindingTemplateBox.Text,
            BindingXBox.Text, BindingYBox.Text, BindingSeriesBox.Text, BindingLabelBox.Text));

    private void OnValidateBinding(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        try
        {
            var draft = BuildBindingDraft();
            var res = _vm.BindingValidate(draft);
            if (res.Value is { } r)
            {
                BindingDigestText.Text = DatasetText.BindingCheckDigestText(r);
                BindingPreviewText.Text = r.Resolved is { } rr ? ResolvedText(rr) : "";
                ShowIssues(BindingIssueList, r.Issues);
                if (r.Valid) { ErrorText.Text = ""; SetStatus("绑定合法且解析成功：可勾选确认后「保存绑定」。"); }
                else { ErrorText.Text = "绑定校验失败：看下方逐条 path/column/fix（列必须按名存在、行键必须存在、chart y 必须数值列）。"; SetStatus("绑定校验未通过。"); }
            }
            else
            {
                ErrorText.Text = Err(res.Response);
            }
        }
        catch (Exception ex)
        {
            ErrorText.Text = "绑定草稿格式错误：" + ex.Message;
        }
    }

    private void OnSaveBinding(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才保存绑定；缺省零写入。"; return; }
        try
        {
            var draft = BuildBindingDraft();
            var res = _vm.BindingSave(draft, confirm);
            if (res.Value is { } r && res.Response.Ok)
            {
                BindingDigestText.Text = "binding_digest=" + (r.BindingDigest ?? "") + " · already=" + (r.Already ? "true" : "false") + " · path=" + (r.Path ?? "");
                ErrorText.Text = "";
                SetStatus("已保存绑定 " + (r.Id ?? "") + "；可「重装配 dry-run」看 output_digest，或用新数据集「换数据预览」。");
                RefreshBindings();
                RefreshSlots();
            }
            else
            {
                ErrorText.Text = Err(res.Response);
                ShowIssues(BindingIssueList, res.Value?.Issues);
            }
        }
        catch (Exception ex)
        {
            ErrorText.Text = "绑定草稿格式错误：" + ex.Message;
        }
    }

    // ------------------------------------------------------------ swap

    private void OnSwapPreview(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var slot = CurrentSlot();
        var ds = SwapDatasetBox.Text.Trim();
        if (slot.Length == 0 || ds.Length == 0) { ErrorText.Text = "换数据预览需要槽位（选中槽位或在「槽位 id」填）与新数据集 id。"; return; }
        var res = _vm.SwapPreview(slot, ds);
        if (res.Value is { } r)
        {
            SwapResultText.Text = DatasetText.SwapPreviewText(r);
            ShowIssues(SwapIssueList, r.Issues);
            ErrorText.Text = "";
            if (r.CanSwap) SetStatus("可以换数据：同 schema 且绑定在新数据上全部解析成功；勾选确认后「应用换数据」。");
            else { SetStatus("不能换数据：看 SwapIssueList（异 schema 列差异 / 行键不存在等）；不会静默丢列或错配行。"); }
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
    }

    private void OnSwapApply(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才应用换数据；缺省零写入。"; return; }
        var slot = CurrentSlot();
        var ds = SwapDatasetBox.Text.Trim();
        if (slot.Length == 0 || ds.Length == 0) { ErrorText.Text = "应用换数据需要槽位与新数据集 id。"; return; }
        var res = _vm.SwapApply(slot, ds, confirm);
        if (res.Value is { } r && res.Response.Ok)
        {
            SwapResultText.Text = "applied · slot=" + (r.Slot ?? "") + " · dataset_digest=" + (r.DatasetDigest ?? "") + " · rows_digest=" + (r.RowsDigest ?? "") +
                " · schema_digest=" + (r.SchemaDigest ?? "") + " · swap=" + (r.Id ?? "") + " · already=" + (r.Already ? "true" : "false") + " · history=" + (r.Path ?? "");
            ShowIssues(SwapIssueList, r.Warnings);
            ErrorText.Text = "";
            SetStatus("已换数据：槽位指向新数据集；旧 dataset/旧产物仍按 digest 保留。点「重装配 dry-run」「保存产物」得到新 output_digest。");
            RefreshSlots();
            RefreshDatasets();
        }
        else
        {
            ErrorText.Text = Err(res.Response);
            ShowIssues(SwapIssueList, res.Value?.Issues);
        }
    }

    // ------------------------------------------------------------ reassemble / output / manifest

    private void OnReassemble(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var slot = CurrentSlot();
        if (slot.Length == 0) { ErrorText.Text = "先在槽位列表选中一个槽位，或在「槽位 id」填值。"; return; }
        var compare = string.IsNullOrWhiteSpace(CompareOldBox.Text) ? null : CompareOldBox.Text.Trim();
        var res = _vm.Reassemble(slot, null, null, compare);
        if (res.Value is { } r)
        {
            ReassembleText.Text = DatasetText.ReassembleText(r);
            OutputDigestText.Text = "output_digest=" + (r.OutputDigest ?? "") + " · dataset_digest=" + (r.Dataset?.DatasetDigest ?? "") + " · rows_digest=" + (r.Dataset?.RowsDigest ?? "");
            ShowIssues(BindingIssueList, r.Issues);
            ErrorText.Text = "";
            SetStatus(r.Ok ? "重装配完成（只读 dry-run）：output_digest 随 dataset/rows/binding/rendered 变化；勾选确认后可「保存产物」。" : "重装配失败：看 BindingIssueList 定位到绑定/行。");
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
    }

    private void OnSaveOutput(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才保存产物；缺省零写入。"; return; }
        var slot = CurrentSlot();
        if (slot.Length == 0) { ErrorText.Text = "先选槽位/填入槽位 id。"; return; }
        var outRel = string.IsNullOrWhiteSpace(OutputOutBox.Text) ? null : OutputOutBox.Text.Trim();
        var res = _vm.OutputSave(slot, null, null, outRel, confirm);
        if (res.Value is { } r && res.Response.Ok)
        {
            OutputDigestText.Text = "output_digest=" + (r.OutputDigest ?? "") + " · dataset_digest=" + (r.DatasetDigest ?? "") + " · rows_digest=" + (r.RowsDigest ?? "") + " · schema_digest=" + (r.SchemaDigest ?? "");
            var outText = DatasetText.NodeText(r.Out);
            OutputResultText.Text = "已保存产物记录 " + (r.Path ?? "") + "（already=" + (r.Already ? "true" : "false") + "）" + (outText.Length > 0 ? " · rendered 文件 " + outText : "");
            ErrorText.Text = "";
            SetStatus("已保存产物：按 output_digest 命名，旧产物不被覆盖；用「生成数据槽位清单」看全部产物与 digest。");
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
    }

    private void OnManifest(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var res = _vm.Manifest();
        if (res.Value is { } r)
        {
            ManifestText.Text = DatasetText.ManifestText(r);
            ErrorText.Text = "";
            SetStatus("清单已生成：数据集/槽位/绑定/产物 digest 与 manifest_digest 可复算；无数据的槽位 dataset_state=n/a。");
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
    }
}
