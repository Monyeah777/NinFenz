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
        RootText.Text = UxText.Get("UxCode_Dataset_RootPrefix") + (_svc.Datasets?.Root ?? UxText.Get("UxCode_Dataset_NotReadyParen")) +
            UxText.Get("UxCode_Dataset_RootStorageHint");
        LinksText.Text = UxText.Get("UxCode_Dataset_InteropPrefix") +
            UxText.Get("UxCode_Dataset_InteropDigestHint");
        ContractColumnsBox.Text = "region:string:required\nmonth:date:required\namount:number:required:min=0\nnote:string";
        ContractIdBox.Text = "sales_contract";
        ContractTitleBox.Text = UxText.Get("UxCode_Dataset_DefaultContractTitle");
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
            SetStatus(UxText.Get("UxCode_Dataset_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Dataset_TryAgainLater")));
            return;
        }
        _vm = new DatasetPageViewModel(_svc.Datasets);
        SetStatus(UxText.Get("UxCode_Dataset_ReadyGuide"));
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
            SetStatus(UxText.Get("UxCode_Dataset_ContractListCountPrefix") + r.Contracts.Count + UxText.Get("UxCode_Dataset_ReadOnlyParen"));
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

    private readonly LocalDrafts _contractDrafts = new();

    private bool OpenContractDraft(string key) => _contractDrafts.Enter(key, ContractIdBox, ContractVersionBox,
        ContractTitleBox, ContractPrimaryKeyBox, ContractColumnsBox);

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
            ErrorText.Text = res.Value is not null ? UxText.Get("UxCode_Dataset_ContractNotFoundPrefix") + id : Err(res.Response);
            return;
        }
        _loading = true;
        _contractDrafts.Leave();
        ContractIdBox.Text = c.Id ?? "";
        ContractTitleBox.Text = c.Title ?? "";
        ContractVersionBox.Text = c.Version ?? "";
        ContractPrimaryKeyBox.Text = DatasetText.PrimaryKeyText(c);
        ContractColumnsBox.Text = DatasetText.ContractColumnsText(c);
        var restored = OpenContractDraft(id + "@" + c.Version);
        _loading = false;
        ContractDigestText.Text = DatasetText.ContractShowDigestText(show);
        ShowIssues(ContractIssueList, show.Issues);
        SetStatus(restored ? UxText.Get("UxCode_Polish_Draft") :
            UxText.Get("UxCode_Dataset_ContractLoadedPrefix") + id + "@" + (ver ?? "") + UxText.Get("UxCode_Dataset_ContractLoadedSuffix"));
    }

    private void OnNewContract(object sender, RoutedEventArgs e)
    {
        _contractDrafts.Leave();
        _loading = true;
        ContractIdBox.Text = "sales_contract";
        ContractTitleBox.Text = UxText.Get("UxCode_Dataset_DefaultContractTitle");
        ContractVersionBox.Text = "1.0.0";
        ContractPrimaryKeyBox.Text = "region,month";
        ContractColumnsBox.Text = "region:string:required\nmonth:date:required\namount:number:required:min=0\nnote:string";
        ContractDigestText.Text = "";
        ContractIssueList.Items.Clear();
        _loading = false;
        SetStatus(OpenContractDraft("") ? UxText.Get("UxCode_Polish_Draft") : UxText.Get("UxCode_Dataset_NewContractHint"));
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
                SetStatus(r.Valid ? UxText.Get("UxCode_Dataset_ContractDraftValid") : UxText.Get("UxCode_Dataset_ContractDraftInvalid"));
                ErrorText.Text = "";
            }
            else
            {
                ErrorText.Text = Err(res.Response);
            }
        }
        catch (FormatException ex)
        {
            ErrorText.Text = UxText.Get("UxCode_Dataset_ColumnFormatErrorPrefix") + ex.Message;
        }
    }

    private void OnSaveContract(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        try
        {
            var confirm = ConfirmCheck.IsChecked == true;
            if (!confirm) { ErrorText.Text = UxText.Get("UxCode_Dataset_SaveContractConfirmRequired"); return; }
            var draft = BuildContractDraft();
            var res = _vm.ContractRegister(draft, confirm);
            if (res.Value is { } r && res.Response.Ok)
            {
                _contractDrafts.Accept();
                ContractDigestText.Text = "contract_digest=" + (r.ContractDigest ?? "") + " · schema_digest=" + (r.SchemaDigest ?? "") +
                    " · already=" + (r.Already ? "true" : "false") + " · path=" + (r.Path ?? "");
                ErrorText.Text = "";
                SetStatus(UxText.Get("UxCode_Dataset_ContractSavedPrefix") + (r.Id ?? "") + "@" + (r.Version ?? "") + "（already=" + (r.Already ? "true" : "false") + "）");
                RefreshContracts();
                return;
            }
            ErrorText.Text = Err(res.Response);
            ShowIssues(ContractIssueList, res.Value?.Issues);
        }
        catch (FormatException ex)
        {
            ErrorText.Text = UxText.Get("UxCode_Dataset_ColumnFormatErrorPrefix") + ex.Message;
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
        if (path.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Dataset_BrowseNeedsPath"); return; }
        try
        {
            DataTextBox.Text = System.IO.File.ReadAllText(path, Encoding.UTF8);
            SelectComp(DataFormatBox, path.EndsWith(".json", StringComparison.OrdinalIgnoreCase) ? "json" : "csv");
            ErrorText.Text = "";
            SetStatus(UxText.Get("UxCode_Dataset_SourceReadPrefix") + System.IO.Path.GetFileName(path) + "（" + DataTextBox.Text.Length + UxText.Get("UxCode_Dataset_SourceReadSuffix"));
        }
        catch (Exception ex)
        {
            ErrorText.Text = UxText.Get("UxCode_Dataset_ReadSourceFailedPrefix") + ex.Message;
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
                if (r.Valid) { ErrorText.Text = ""; SetStatus(UxText.Get("UxCode_Dataset_DataValidHint") + (r.FormulaRiskCount == 0 ? "" : UxText.Get("UxCode_Dataset_FormulaRiskSuffix"))); }
                else { ErrorText.Text = UxText.Get("UxCode_Dataset_DataInvalidPrefix") + DatasetText.Num(r.IssueCount) + UxText.Get("UxCode_Dataset_DataInvalidIssueSuffix"); SetStatus(UxText.Get("UxCode_Dataset_DataValidationFailedStatus")); }
            }
            else
            {
                ErrorText.Text = Err(res.Response);
            }
        }
        catch (Exception ex)
        {
            ErrorText.Text = UxText.Get("UxCode_Dataset_ValidateDataFailedPrefix") + ex.Message;
        }
    }

    private void OnImport(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = UxText.Get("UxCode_Dataset_ImportConfirmRequired"); return; }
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
                SetStatus(UxText.Get("UxCode_Dataset_ImportedPrefix") + (r.Id ?? "") + UxText.Get("UxCode_Dataset_ImportedIntoSlot") + (r.Slot ?? "") + UxText.Get("UxCode_Dataset_ImportedSuffix"));
                RefreshDatasets();
                RefreshSlots();
            }
            else
            {
                ErrorText.Text = Err(res.Response);
                ShowIssues(DatasetIssueList, res.Value?.Issues);
                SetStatus(UxText.Get("UxCode_Dataset_ImportRejected"));
            }
        }
        catch (Exception ex)
        {
            ErrorText.Text = UxText.Get("UxCode_Dataset_ImportFailedPrefix") + ex.Message;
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
            SetStatus(UxText.Get("UxCode_Dataset_DatasetListCountPrefix") + r.Datasets.Count + UxText.Get("UxCode_Dataset_ReadOnlyParen"));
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
            ErrorText.Text = res.Value is not null ? UxText.Get("UxCode_Dataset_DatasetNotFoundPrefix") + id : Err(res.Response);
            return;
        }
        DatasetDigestText.Text = DatasetText.DatasetShowDigestText(show, ds);
        ShowIssues(DatasetIssueList, show.Verify?.Issues ?? show.Issues);
        if (string.IsNullOrWhiteSpace(SwapDatasetBox.Text)) SwapDatasetBox.Text = id;
        SetStatus(UxText.Get("UxCode_Dataset_DatasetLoadedPrefix") + id + UxText.Get("UxCode_Dataset_DatasetLoadedSuffix"));
    }

    private void OnVerifyDataset(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var id = SelectedId(DatasetList);
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Dataset_VerifyNeedsDataset"); return; }
        var res = _vm.DatasetVerify(id);
        if (res.Value is { } r)
        {
            DatasetDigestText.Text = DatasetText.VerifyDigestText(r);
            ShowIssues(DatasetIssueList, r.Issues);
            SetStatus(r.Verdict == "pass" ? UxText.Get("UxCode_Dataset_VerifyPassed") :
                (r.Verdict == "stale" ? UxText.Get("UxCode_Dataset_VerifyStale") : UxText.Get("UxCode_Dataset_VerifyFailed")));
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
            SetStatus(UxText.Get("UxCode_Dataset_SlotListCountPrefix") + r.Slots.Count + UxText.Get("UxCode_Dataset_ReadOnlyParen"));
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
            ErrorText.Text = res.Value is not null ? UxText.Get("UxCode_Dataset_SlotNotFoundPrefix") + slot : Err(res.Response);
            return;
        }
        SlotShowText.Text = DatasetText.SlotShowText(show);
        SlotDatasetBox.Text = s.DatasetId ?? "";
        SlotTitleBox.Text = s.Title ?? "";
        if (string.IsNullOrWhiteSpace(DataSlotBox.Text)) DataSlotBox.Text = s.Id ?? "";
        if (string.IsNullOrWhiteSpace(SwapDatasetBox.Text) && (s.DatasetId ?? "").Length > 0) SwapDatasetBox.Text = s.DatasetId ?? "";
        SetStatus(UxText.Get("UxCode_Dataset_SlotLoadedPrefix") + slot + UxText.Get("UxCode_Dataset_SlotLoadedSuffix"));
    }

    private void OnSlotSave(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = UxText.Get("UxCode_Dataset_SaveSlotConfirmRequired"); return; }
        var slot = string.IsNullOrWhiteSpace(DataSlotBox.Text) ? FirstToken(SlotList.SelectedItem?.ToString()) : DataSlotBox.Text.Trim();
        if (slot.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Dataset_SlotIdRequired"); return; }
        var dsId = string.IsNullOrWhiteSpace(SlotDatasetBox.Text) ? null : SlotDatasetBox.Text.Trim();
        var res = _vm.SlotSave(slot, ContractIdBox.Text.Trim(), dsId, confirm,
            string.IsNullOrWhiteSpace(ContractVersionBox.Text) ? null : ContractVersionBox.Text.Trim(),
            string.IsNullOrWhiteSpace(SlotTitleBox.Text) ? null : SlotTitleBox.Text.Trim());
        if (res.Value is { } r && res.Response.Ok)
        {
            ErrorText.Text = "";
            SetStatus(UxText.Get("UxCode_Dataset_SlotSavedPrefix") + (r.Slot ?? "") + "（already=" + (r.Already ? "true" : "false") + "）· schema_digest=" + (r.SchemaDigest ?? "") + " · dataset_digest=" + (r.DatasetDigest ?? ""));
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
            SetStatus(UxText.Get("UxCode_Dataset_BindingListCountPrefix") + r.Bindings.Count + UxText.Get("UxCode_Dataset_ReadOnlyParen"));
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
        SetStatus(UxText.Get("UxCode_Dataset_NewBindingHint"));
    }

    private void LoadSelectedBinding()
    {
        if (_vm is null) return;
        var id = SelectedId(BindingList);
        if (id.Length == 0) return;
        var res = _vm.BindingShow(id);
        if (res.Value is not { Found: true, Binding: { } b } show)
        {
            ErrorText.Text = res.Value is not null ? UxText.Get("UxCode_Dataset_BindingNotFoundPrefix") + id : Err(res.Response);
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
        SetStatus(UxText.Get("UxCode_Dataset_BindingLoadedPrefix") + id + UxText.Get("UxCode_Dataset_BindingLoadedSuffix"));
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
                if (r.Valid) { ErrorText.Text = ""; SetStatus(UxText.Get("UxCode_Dataset_BindingValidStatus")); }
                else { ErrorText.Text = UxText.Get("UxCode_Dataset_BindingInvalidStatus"); SetStatus(UxText.Get("UxCode_Dataset_BindingCheckFailedStatus")); }
            }
            else
            {
                ErrorText.Text = Err(res.Response);
            }
        }
        catch (Exception ex)
        {
            ErrorText.Text = UxText.Get("UxCode_Dataset_BindingFormatErrorPrefix") + ex.Message;
        }
    }

    private void OnSaveBinding(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = UxText.Get("UxCode_Dataset_SaveBindingConfirmRequired"); return; }
        try
        {
            var draft = BuildBindingDraft();
            var res = _vm.BindingSave(draft, confirm);
            if (res.Value is { } r && res.Response.Ok)
            {
                BindingDigestText.Text = "binding_digest=" + (r.BindingDigest ?? "") + " · already=" + (r.Already ? "true" : "false") + " · path=" + (r.Path ?? "");
                ErrorText.Text = "";
                SetStatus(UxText.Get("UxCode_Dataset_BindingSavedPrefix") + (r.Id ?? "") + UxText.Get("UxCode_Dataset_BindingSavedSuffix"));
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
            ErrorText.Text = UxText.Get("UxCode_Dataset_BindingFormatErrorPrefix") + ex.Message;
        }
    }

    // ------------------------------------------------------------ swap

    private void OnSwapPreview(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var slot = CurrentSlot();
        var ds = SwapDatasetBox.Text.Trim();
        if (slot.Length == 0 || ds.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Dataset_SwapPreviewNeedsSlotDataset"); return; }
        var res = _vm.SwapPreview(slot, ds);
        if (res.Value is { } r)
        {
            SwapResultText.Text = DatasetText.SwapPreviewText(r);
            ShowIssues(SwapIssueList, r.Issues);
            ErrorText.Text = "";
            if (r.CanSwap) SetStatus(UxText.Get("UxCode_Dataset_SwapAvailableStatus"));
            else { SetStatus(UxText.Get("UxCode_Dataset_SwapUnavailableStatus")); }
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
        if (!confirm) { ErrorText.Text = UxText.Get("UxCode_Dataset_ApplySwapConfirmRequired"); return; }
        var slot = CurrentSlot();
        var ds = SwapDatasetBox.Text.Trim();
        if (slot.Length == 0 || ds.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Dataset_ApplySwapNeedsSlotDataset"); return; }
        var res = _vm.SwapApply(slot, ds, confirm);
        if (res.Value is { } r && res.Response.Ok)
        {
            SwapResultText.Text = "applied · slot=" + (r.Slot ?? "") + " · dataset_digest=" + (r.DatasetDigest ?? "") + " · rows_digest=" + (r.RowsDigest ?? "") +
                " · schema_digest=" + (r.SchemaDigest ?? "") + " · swap=" + (r.Id ?? "") + " · already=" + (r.Already ? "true" : "false") + " · history=" + (r.Path ?? "");
            ShowIssues(SwapIssueList, r.Warnings);
            ErrorText.Text = "";
            SetStatus(UxText.Get("UxCode_Dataset_SwapAppliedStatus"));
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
        if (slot.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Dataset_ReassembleNeedsSlot"); return; }
        var compare = string.IsNullOrWhiteSpace(CompareOldBox.Text) ? null : CompareOldBox.Text.Trim();
        var res = _vm.Reassemble(slot, null, null, compare);
        if (res.Value is { } r)
        {
            ReassembleText.Text = DatasetText.ReassembleText(r);
            OutputDigestText.Text = "output_digest=" + (r.OutputDigest ?? "") + " · dataset_digest=" + (r.Dataset?.DatasetDigest ?? "") + " · rows_digest=" + (r.Dataset?.RowsDigest ?? "");
            ShowIssues(BindingIssueList, r.Issues);
            ErrorText.Text = "";
            SetStatus(r.Ok ? UxText.Get("UxCode_Dataset_ReassembleDoneStatus") : UxText.Get("UxCode_Dataset_ReassembleFailedStatus"));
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
        if (!confirm) { ErrorText.Text = UxText.Get("UxCode_Dataset_SaveOutputConfirmRequired"); return; }
        var slot = CurrentSlot();
        if (slot.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Dataset_OutputNeedsSlot"); return; }
        var outRel = string.IsNullOrWhiteSpace(OutputOutBox.Text) ? null : OutputOutBox.Text.Trim();
        var res = _vm.OutputSave(slot, null, null, outRel, confirm);
        if (res.Value is { } r && res.Response.Ok)
        {
            OutputDigestText.Text = "output_digest=" + (r.OutputDigest ?? "") + " · dataset_digest=" + (r.DatasetDigest ?? "") + " · rows_digest=" + (r.RowsDigest ?? "") + " · schema_digest=" + (r.SchemaDigest ?? "");
            var outText = DatasetText.NodeText(r.Out);
            OutputResultText.Text = UxText.Get("UxCode_Dataset_OutputSavedPrefix") + (r.Path ?? "") + "（already=" + (r.Already ? "true" : "false") + "）" + (outText.Length > 0 ? UxText.Get("UxCode_Dataset_OutputRenderedFileSuffix") + outText : "");
            ErrorText.Text = "";
            SetStatus(UxText.Get("UxCode_Dataset_OutputSavedStatus"));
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
            SetStatus(UxText.Get("UxCode_Dataset_ManifestGeneratedStatus"));
        }
        else
        {
            ErrorText.Text = Err(res.Response);
        }
    }
}
