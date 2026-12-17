using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-22 数据槽位（Dataset Slot）Studio 页：列契约编辑/校验/保存 → CSV/JSON 导入/校验（错误定位到列/行/path/fix）→
/// 槽位（声明契约+当前 dataset digest）→ 正文/表格/图表绑定（按列名/行键/范围/角色类型；不按位置/不执行模板表达式）→
/// 换数据预览/应用（同 schema + 绑定通过才可换；异 schema 定位到列）→ 重装配 output_digest / 对比旧 dataset → 产物保存 → 清单 digest。
/// 不在 C# 另造规则：全部经 DatasetService 走同一 Rust 核心 op，与 CLI/MCP 同 dataset_digest/rows_digest/schema_digest/issues。
/// 键盘可达（Tab/Enter：列表回车加载、按钮可聚焦）、AutomationProperties.Name、LiveSetting 读屏；状态以文字表达、不只颜色。
/// UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// </summary>
public sealed partial class DatasetPage : Page
{
    private bool _loading;

    public DatasetPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static bool Truth(JsonNode? n)
    {
        try { return n is JsonValue v && v.TryGetValue<bool>(out var b) && b; } catch { return false; }
    }

    private static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    private static string Err(CoreResponse r) =>
        (r.Error?.Code ?? "") + " · " + (r.Error?.Message ?? "") + " · 修复指引：" + (r.Error?.Fix ?? "");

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

    private void ShowIssues(ListView lv, JsonNode? arr)
    {
        lv.Items.Clear();
        if (arr is not JsonArray a) return;
        foreach (var it in a)
        {
            if (it is not JsonObject o) continue;
            var col = o["column"] is null ? "" : " column=" + S(o["column"]);
            var row = o["row"] is null ? "" : " row=" + S(o["row"]);
            var line = o["line"] is null ? "" : " line=" + S(o["line"]);
            var sev = S(o["severity"]);
            lv.Items.Add("[" + S(o["code"]) + "]" + (sev.Length > 0 && sev != "error" ? "(" + sev + ")" : "") +
                " " + S(o["path"]) + col + row + line + " : " + S(o["message"]) + " → 修复：" + S(o["fix"]));
        }
    }

    private string CurrentSlot()
    {
        var sel = FirstToken(SlotList.SelectedItem?.ToString());
        if (sel.Length > 0) return sel;
        return DataSlotBox.Text.Trim();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Datasets?.Root ?? "(未就绪)") +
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
        if (AppServices.Datasets is null)
        {
            SetStatus("数据槽位服务未就绪：" + (AppServices.Error ?? "请稍后重试"));
            return;
        }
        SetStatus("就绪：先「验证契约/保存契约」→ 贴入 CSV/JSON「校验数据/导入」→ 选数据集「保存槽位」→ 填绑定「校验并预览/保存绑定」→ 选新数据集「换数据预览/应用」→「重装配」「保存产物」「生成清单」。");
        RefreshContracts();
        RefreshDatasets();
        RefreshSlots();
        RefreshBindings();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    // ------------------------------------------------------------ contracts

    private void RefreshContracts()
    {
        if (AppServices.Datasets is null) return;
        _loading = true;
        ContractList.Items.Clear();
        var res = AppServices.Datasets.ContractList();
        if (res.Result is JsonObject r && r["contracts"] is JsonArray cs)
        {
            foreach (var c in cs)
            {
                if (c is not JsonObject o) continue;
                ContractList.Items.Add(S(o["id"]) + "@" + S(o["version"]) + " · " + S(o["title"]) + " · columns=" + S(o["column_count"]) +
                    " · contract_digest=" + Short(S(o["contract_digest"])) + " · schema_digest=" + Short(S(o["schema_digest"])) + " · " + S(o["path"]));
            }
            SetStatus("契约列表：count=" + cs.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(res);
        }
        _loading = false;
    }

    private void OnRefreshContracts(object sender, RoutedEventArgs e) => RefreshContracts();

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
        if (AppServices.Datasets is null) return;
        var token = SelectedId(ContractList);
        if (token.Length == 0) return;
        var bits = token.Split('@');
        var id = bits[0];
        var ver = bits.Length > 1 ? bits[1] : null;
        var res = AppServices.Datasets.ContractShow(id, ver);
        if (res.Result is not JsonObject r || !Truth(r["found"]) || r["contract"] is not JsonObject c)
        {
            ErrorText.Text = res.Result is JsonObject ? "未找到契约 " + id : Err(res);
            return;
        }
        _loading = true;
        ContractIdBox.Text = S(c["id"]);
        ContractTitleBox.Text = S(c["title"]);
        ContractVersionBox.Text = S(c["version"]);
        ContractPrimaryKeyBox.Text = string.Join(",", (c["primary_key"] as JsonArray ?? new JsonArray()).Select(x => S(x)));
        var sb = new StringBuilder();
        if (c["columns"] is JsonArray cols)
        {
            foreach (var col in cols)
            {
                if (col is not JsonObject co) continue;
                var line = S(co["name"]) + ":" + S(co["type"]);
                if (Truth(co["required"])) line += ":required";
                if (Truth(co["unique"])) line += ":unique";
                if (co["minimum"] is not null) line += ":min=" + S(co["minimum"]);
                if (co["maximum"] is not null) line += ":max=" + S(co["maximum"]);
                if (co["min_length"] is not null) line += ":minlen=" + S(co["min_length"]);
                if (co["max_length"] is not null) line += ":maxlen=" + S(co["max_length"]);
                if (co["enum"] is JsonArray ea) line += ":enum=" + string.Join("|", ea.Select(x => S(x)));
                if (co["pattern"] is not null) line += ":pattern=" + S(co["pattern"]);
                sb.AppendLine(line);
            }
        }
        ContractColumnsBox.Text = sb.ToString().TrimEnd();
        _loading = false;
        ContractDigestText.Text = "contract_digest=" + S(r["contract_digest"]) + " · schema_digest=" + S(r["schema_digest"]) +
            " · versions=" + string.Join(",", (r["versions"] as JsonArray ?? new JsonArray()).Select(x => S(x)));
        ShowIssues(ContractIssueList, r["issues"]);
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

    private JsonObject BuildContractDraft()
    {
        var draft = new JsonObject
        {
            ["schema"] = "nf-dataset-contract/1",
            ["id"] = ContractIdBox.Text.Trim(),
            ["title"] = string.IsNullOrWhiteSpace(ContractTitleBox.Text) ? ContractIdBox.Text.Trim() : ContractTitleBox.Text.Trim(),
            ["version"] = string.IsNullOrWhiteSpace(ContractVersionBox.Text) ? "1.0.0" : ContractVersionBox.Text.Trim(),
        };
        var cols = new JsonArray();
        foreach (var raw in ContractColumnsBox.Text.Replace("\r", "").Split('\n'))
        {
            var line = raw.Trim();
            if (line.Length == 0 || line.StartsWith("#")) continue;
            var parts = line.Split(':');
            if (parts.Length < 2) throw new FormatException("列定义至少 name:type：" + line);
            var col = new JsonObject { ["name"] = parts[0].Trim(), ["type"] = parts[1].Trim() };
            for (var i = 2; i < parts.Length; i++)
            {
                var tok = parts[i].Trim();
                if (tok.Length == 0) continue;
                if (tok == "required") { col["required"] = true; continue; }
                if (tok == "unique") { col["unique"] = true; continue; }
                if (tok.StartsWith("min=")) { col["minimum"] = double.Parse(tok.Substring(4), CultureInfo.InvariantCulture); continue; }
                if (tok.StartsWith("max=")) { col["maximum"] = double.Parse(tok.Substring(4), CultureInfo.InvariantCulture); continue; }
                if (tok.StartsWith("minlen=")) { col["min_length"] = int.Parse(tok.Substring(7), CultureInfo.InvariantCulture); continue; }
                if (tok.StartsWith("maxlen=")) { col["max_length"] = int.Parse(tok.Substring(7), CultureInfo.InvariantCulture); continue; }
                if (tok.StartsWith("enum="))
                {
                    var ea = new JsonArray();
                    foreach (var v in tok.Substring(5).Split('|'))
                    {
                        if (v.Trim().Length > 0) ea.Add(v.Trim());
                    }
                    col["enum"] = ea;
                    continue;
                }
                if (tok.StartsWith("pattern="))
                {
                    col["pattern"] = string.Join(":", parts.Skip(i).ToArray()).Substring(8);
                    break;
                }
                throw new FormatException("未知列约束标记：" + tok + "（支持 required/unique/min=/max=/minlen=/maxlen=/enum=/pattern=）");
            }
            cols.Add(col);
        }
        draft["columns"] = cols;
        var pk = ContractPrimaryKeyBox.Text.Split(',').Select(x => x.Trim()).Where(x => x.Length > 0).ToArray();
        if (pk.Length > 0)
        {
            var pa = new JsonArray();
            foreach (var p in pk) pa.Add(p);
            draft["primary_key"] = pa;
        }
        return draft;
    }

    private void OnValidateContract(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        try
        {
            var draft = BuildContractDraft();
            var res = AppServices.Datasets.ContractValidate(draft);
            if (res.Result is JsonObject r)
            {
                ContractDigestText.Text = "valid=" + (Truth(r["valid"]) ? "true" : "false") + " · contract_digest=" + S(r["contract_digest"]) +
                    " · schema_digest=" + S(r["schema_digest"]);
                ShowIssues(ContractIssueList, r["issues"]);
                SetStatus(Truth(r["valid"]) ? "契约草稿合法：可勾选确认后保存。" : "契约草稿有问题：看下方逐条 path/column/fix。");
                ErrorText.Text = "";
            }
            else
            {
                ErrorText.Text = Err(res);
            }
        }
        catch (FormatException ex)
        {
            ErrorText.Text = "列定义格式错误：" + ex.Message;
        }
    }

    private void OnSaveContract(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        try
        {
            var confirm = ConfirmCheck.IsChecked == true;
            if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才保存契约；缺省零写入。"; return; }
            var draft = BuildContractDraft();
            var res = AppServices.Datasets.ContractRegister(draft, confirm);
            if (res.Result is JsonObject r)
            {
                ContractDigestText.Text = "contract_digest=" + S(r["contract_digest"]) + " · schema_digest=" + S(r["schema_digest"]) +
                    " · already=" + (Truth(r["already"]) ? "true" : "false") + " · path=" + S(r["path"]);
                ErrorText.Text = "";
                SetStatus("已保存契约 " + S(r["id"]) + "@" + S(r["version"]) + "（already=" + (Truth(r["already"]) ? "true" : "false") + "）");
                RefreshContracts();
                return;
            }
            ErrorText.Text = Err(res);
            ShowIssues(ContractIssueList, res.Result?["issues"]);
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
        if (AppServices.Datasets is null) return;
        try
        {
            var (text, name) = ReadDataSource();
            var fmt = Comp(DataFormatBox);
            if (fmt.Length == 0) fmt = "csv";
            var slot = string.IsNullOrWhiteSpace(DataSlotBox.Text) ? null : DataSlotBox.Text.Trim();
            CoreResponse res;
            try
            {
                res = AppServices.Datasets.ValidateDataWithContract(BuildContractDraft(), text, fmt, name, slot);
            }
            catch (FormatException)
            {
                res = AppServices.Datasets.ValidateData(ContractIdBox.Text.Trim(), text, fmt, name, slot, ContractVersionBox.Text.Trim());
            }
            if (res.Result is JsonObject r)
            {
                DatasetDigestText.Text = "valid=" + (Truth(r["valid"]) ? "true" : "false") + " · format=" + S(r["format"]) + " · rows=" + S(r["row_count"]) +
                    " · source_digest=" + S(r["source_digest"]) + (r["dataset_digest"] is null ? "" : " · dataset_digest=" + S(r["dataset_digest"]) + " · rows_digest=" + S(r["rows_digest"]));
                ShowIssues(DatasetIssueList, r["issues"]);
                if (Truth(r["valid"])) { ErrorText.Text = ""; SetStatus("数据校验通过：可勾选确认后「导入并保存数据集」。" + (S(r["formula_risk_count"]) == "0" ? "" : " 有公式风险单元格：仅按文本处理、不执行。")); }
                else { ErrorText.Text = "数据不符合契约：看下方逐条列/行/path/fix（已有 " + S(r["issue_count"]) + " 条问题）。"; SetStatus("数据校验未通过（不产出 dataset）。"); }
            }
            else
            {
                ErrorText.Text = Err(res);
            }
        }
        catch (Exception ex)
        {
            ErrorText.Text = "校验数据失败：" + ex.Message;
        }
    }

    private void OnImport(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才导入落盘；缺省零写入。"; return; }
        try
        {
            var (text, name) = ReadDataSource();
            var fmt = Comp(DataFormatBox);
            if (fmt.Length == 0) fmt = "csv";
            var res = AppServices.Datasets.Import(ContractIdBox.Text.Trim(), text, fmt, name, DataSlotBox.Text.Trim(), confirm);
            if (res.Result is JsonObject r && res.Ok)
            {
                DatasetDigestText.Text = "dataset_id=" + S(r["id"]) + " · dataset_digest=" + S(r["dataset_digest"]) + " · rows_digest=" + S(r["rows_digest"]) +
                    " · schema_digest=" + S(r["schema_digest"]) + " · source_digest=" + S(r["source_digest"]) + " · rows=" + S(r["row_count"]) + " · already=" + (Truth(r["already"]) ? "true" : "false");
                ErrorText.Text = "";
                SetStatus("已导入 " + S(r["id"]) + " 到槽位 " + S(r["slot"]) + "；用「换数据预览」验证同 schema 替换与绑定。");
                RefreshDatasets();
                RefreshSlots();
            }
            else
            {
                ErrorText.Text = Err(res);
                ShowIssues(DatasetIssueList, res.Result?["issues"]);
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
        if (AppServices.Datasets is null) return;
        _loading = true;
        DatasetList.Items.Clear();
        var res = AppServices.Datasets.DatasetList();
        if (res.Result is JsonObject r && r["datasets"] is JsonArray ds)
        {
            foreach (var d in ds)
            {
                if (d is not JsonObject o) continue;
                DatasetList.Items.Add(S(o["id"]) + " · slot=" + S(o["slot"]) + " · contract=" + S(o["contract_id"]) + "@" + S(o["contract_version"]) +
                    " · rows=" + S(o["row_count"]) + " · state=" + S(o["state"]) + " · dataset_digest=" + Short(S(o["dataset_digest"])) +
                    " · rows_digest=" + Short(S(o["rows_digest"])) + " · schema_digest=" + Short(S(o["schema_digest"])));
            }
            SetStatus("数据集列表：count=" + ds.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(res);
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
        if (AppServices.Datasets is null) return;
        var id = SelectedId(DatasetList);
        if (id.Length == 0) return;
        var res = AppServices.Datasets.DatasetShow(id);
        if (res.Result is not JsonObject r || !Truth(r["found"]) || r["dataset"] is not JsonObject ds)
        {
            ErrorText.Text = res.Result is JsonObject ? "未找到数据集 " + id : Err(res);
            return;
        }
        var v = r["verify"] as JsonObject;
        DatasetDigestText.Text = "dataset=" + S(ds["id"]) + " · dataset_digest=" + S(ds["dataset_digest"]) + " · rows_digest=" + S(ds["rows_digest"]) +
            " · schema_digest=" + S(ds["schema_digest"]) + " · source_digest=" + S(ds["source_digest"]) + " · verify=" + (v is null ? "?" : S(v["verdict"]));
        ShowIssues(DatasetIssueList, v?["issues"] ?? r["issues"]);
        if (string.IsNullOrWhiteSpace(SwapDatasetBox.Text)) SwapDatasetBox.Text = id;
        SetStatus("已加载数据集 " + id + "；点「复核摘要 verify」复算 digest，或把它填进「换数据目标数据集 id」做同 schema 换数据。");
    }

    private void OnVerifyDataset(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        var id = SelectedId(DatasetList);
        if (id.Length == 0) { ErrorText.Text = "先在数据集列表选中一个数据集（或点「刷新数据集列表」）。"; return; }
        var res = AppServices.Datasets.DatasetVerify(id);
        if (res.Result is JsonObject r)
        {
            DatasetDigestText.Text = "verify " + S(r["id"]) + " · ok=" + (Truth(r["ok"]) ? "true" : "false") + " · verdict=" + S(r["verdict"]) +
                " · checks=" + (r["checks"] is null ? "" : r["checks"]!.ToJsonString());
            ShowIssues(DatasetIssueList, r["issues"]);
            SetStatus(S(r["verdict"]) == "pass" ? "verify 通过：rows/dataset/contract/schema/id 摘要全部复算一致。" :
                (S(r["verdict"]) == "stale" ? "verify=stale：源字节已变；旧数据集不当作新数据（重新导入）。" : "verify=failed：看 issues 定位问题。"));
        }
        else
        {
            ErrorText.Text = Err(res);
        }
    }

    // ------------------------------------------------------------ slots

    private void RefreshSlots()
    {
        if (AppServices.Datasets is null) return;
        _loading = true;
        SlotList.Items.Clear();
        var res = AppServices.Datasets.SlotList();
        if (res.Result is JsonObject r && r["slots"] is JsonArray ss)
        {
            foreach (var s in ss)
            {
                if (s is not JsonObject o) continue;
                SlotList.Items.Add(S(o["id"]) + " · contract=" + S(o["contract_id"]) + "@" + S(o["contract_version"]) + " · dataset_id=" + S(o["dataset_id"]) +
                    " · bindings=" + S(o["binding_count"]) + " · stale=" + (Truth(o["stale"]) ? "true" : "false") + " · dataset_digest=" + Short(S(o["dataset_digest"])));
            }
            SetStatus("槽位列表：count=" + ss.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(res);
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
        if (AppServices.Datasets is null) return;
        var slot = SelectedId(SlotList);
        if (slot.Length == 0) return;
        var res = AppServices.Datasets.SlotShow(slot);
        if (res.Result is not JsonObject r || !Truth(r["found"]) || r["slot_doc"] is not JsonObject s)
        {
            ErrorText.Text = res.Result is JsonObject ? "未找到槽位 " + slot : Err(res);
            return;
        }
        var sb = new StringBuilder();
        sb.AppendLine("槽位 " + S(s["id"]) + " · title=" + S(s["title"]) + " · contract=" + S(s["contract_id"]) + "@" + S(s["contract_version"]) + " · contract_digest=" + S(s["contract_digest"]) + " · schema_digest=" + S(s["schema_digest"]));
        sb.AppendLine("dataset_id=" + S(s["dataset_id"]) + " · dataset_digest=" + S(s["dataset_digest"]) + " · rows_digest=" + S(s["rows_digest"]));
        if (r["bindings"] is JsonArray bs)
        {
            foreach (var b in bs)
            {
                if (b is JsonObject bo) sb.AppendLine("  binding " + S(bo["id"]) + " → " + (bo["target"]?.ToJsonString() ?? "") + " · digest=" + Short(S(bo["binding_digest"])));
            }
        }
        SlotShowText.Text = sb.ToString();
        SlotDatasetBox.Text = S(s["dataset_id"]);
        SlotTitleBox.Text = S(s["title"]);
        if (string.IsNullOrWhiteSpace(DataSlotBox.Text)) DataSlotBox.Text = S(s["id"]);
        if (string.IsNullOrWhiteSpace(SwapDatasetBox.Text) && S(s["dataset_id"]).Length > 0) SwapDatasetBox.Text = S(s["dataset_id"]);
        SetStatus("已加载槽位 " + slot + "；可改标题/指向数据集（须同契约）并「保存槽位」，或选新数据集「换数据预览」。");
    }

    private void OnSlotSave(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才保存槽位；缺省零写入。"; return; }
        var slot = string.IsNullOrWhiteSpace(DataSlotBox.Text) ? FirstToken(SlotList.SelectedItem?.ToString()) : DataSlotBox.Text.Trim();
        if (slot.Length == 0) { ErrorText.Text = "先在「槽位 id」填入槽位名（如 sales）。"; return; }
        var dsId = string.IsNullOrWhiteSpace(SlotDatasetBox.Text) ? null : SlotDatasetBox.Text.Trim();
        var res = AppServices.Datasets.SlotSave(slot, ContractIdBox.Text.Trim(), dsId, confirm,
            string.IsNullOrWhiteSpace(ContractVersionBox.Text) ? null : ContractVersionBox.Text.Trim(),
            string.IsNullOrWhiteSpace(SlotTitleBox.Text) ? null : SlotTitleBox.Text.Trim());
        if (res.Result is JsonObject r && res.Ok)
        {
            ErrorText.Text = "";
            SetStatus("已保存槽位 " + S(r["slot"]) + "（already=" + (Truth(r["already"]) ? "true" : "false") + "）· schema_digest=" + S(r["schema_digest"]) + " · dataset_digest=" + S(r["dataset_digest"]));
            RefreshSlots();
        }
        else
        {
            ErrorText.Text = Err(res);
        }
    }

    // ------------------------------------------------------------ bindings

    private void RefreshBindings()
    {
        if (AppServices.Datasets is null) return;
        _loading = true;
        BindingList.Items.Clear();
        var res = AppServices.Datasets.BindingList();
        if (res.Result is JsonObject r && r["bindings"] is JsonArray bs)
        {
            foreach (var b in bs)
            {
                if (b is not JsonObject o) continue;
                var t = o["target"] as JsonObject;
                BindingList.Items.Add(S(o["id"]) + " · slot=" + S(o["slot"]) + " · target=" + (t is null ? "" : S(t["kind"]) + ":" + S(t["ref"])) +
                    " · binding_digest=" + Short(S(o["binding_digest"])));
            }
            SetStatus("绑定列表：count=" + bs.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(res);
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
        if (AppServices.Datasets is null) return;
        var id = SelectedId(BindingList);
        if (id.Length == 0) return;
        var res = AppServices.Datasets.BindingShow(id);
        if (res.Result is not JsonObject r || !Truth(r["found"]) || r["binding"] is not JsonObject b)
        {
            ErrorText.Text = res.Result is JsonObject ? "未找到绑定 " + id : Err(res);
            return;
        }
        _loading = true;
        BindingIdBox.Text = S(b["id"]);
        var t = b["target"] as JsonObject;
        if (t is not null) { SelectComp(BindingKindBox, S(t["kind"])); BindingRefBox.Text = S(t["ref"]); }
        var sc = b["scope"] as JsonObject;
        if (sc is not null)
        {
            BindingColumnsBox.Text = string.Join(",", (sc["columns"] as JsonArray ?? new JsonArray()).Select(x => S(x)));
            var rows = sc["rows"] as JsonObject;
            if (rows is not null)
            {
                var mode = S(rows["mode"]);
                SelectComp(BindingRowsModeBox, mode);
                BindingRowsValueBox.Text = mode switch
                {
                    "where" => rows["where"]?.ToJsonString() ?? "[]",
                    "pk" => rows["values"]?.ToJsonString() ?? "[]",
                    "range" => S(rows["start"]) + "," + S(rows["end"]),
                    "index" => string.Join(",", (rows["indexes"] as JsonArray ?? new JsonArray()).Select(x => S(x))),
                    "digest" => string.Join(",", (rows["digests"] as JsonArray ?? new JsonArray()).Select(x => S(x))),
                    _ => "",
                };
            }
        }
        BindingTemplateBox.Text = S(b["template"]);
        var roles = b["roles"] as JsonObject;
        BindingXBox.Text = roles is null ? "" : S(roles["x"]);
        BindingYBox.Text = roles is null ? "" : string.Join(",", (roles["y"] as JsonArray ?? new JsonArray()).Select(x => S(x)));
        BindingSeriesBox.Text = roles is null ? "" : S(roles["series"]);
        BindingLabelBox.Text = roles is null ? "" : S(roles["label"]);
        BindingDigestText.Text = "binding_digest=" + S(b["binding_digest"]);
        var sr = b["sample_rendering"] as JsonObject;
        BindingPreviewText.Text = sr is null ? "" : ResolvedText(sr);
        ShowIssues(BindingIssueList, r["issues"]);
        _loading = false;
        SetStatus("已加载绑定 " + id + "；修改后可「校验并预览绑定」或勾选确认后「保存绑定（新 id 或同 digest 幂等）」。");
    }

    private JsonObject BuildBindingDraft()
    {
        var b = new JsonObject
        {
            ["schema"] = "nf-dataset-binding/1",
            ["id"] = BindingIdBox.Text.Trim(),
            ["slot"] = CurrentSlot(),
            ["target"] = new JsonObject { ["kind"] = Comp(BindingKindBox), ["ref"] = BindingRefBox.Text.Trim() },
        };
        var cols = new JsonArray();
        foreach (var c in BindingColumnsBox.Text.Split(',').Select(x => x.Trim()).Where(x => x.Length > 0)) cols.Add(c);
        var mode = Comp(BindingRowsModeBox);
        if (mode.Length == 0) mode = "all";
        var val = BindingRowsValueBox.Text.Trim();
        JsonObject rows;
        switch (mode)
        {
            case "all":
                rows = new JsonObject { ["mode"] = "all" };
                break;
            case "range":
                {
                    var p = val.Split(',').Select(x => int.Parse(x.Trim(), CultureInfo.InvariantCulture)).ToArray();
                    if (p.Length != 2) throw new FormatException("range 需要 start,end（0-based 闭区间）");
                    rows = new JsonObject { ["mode"] = "range", ["start"] = p[0], ["end"] = p[1] };
                    break;
                }
            case "index":
                {
                    var ia = new JsonArray();
                    foreach (var x in val.Split(',').Where(x => x.Trim().Length > 0)) ia.Add(int.Parse(x.Trim(), CultureInfo.InvariantCulture));
                    rows = new JsonObject { ["mode"] = "index", ["indexes"] = ia };
                    break;
                }
            case "digest":
                {
                    var da = new JsonArray();
                    foreach (var x in val.Split(',').Where(x => x.Trim().Length > 0)) da.Add(x.Trim());
                    rows = new JsonObject { ["mode"] = "digest", ["digests"] = da };
                    break;
                }
            case "where":
                {
                    var parsed = JsonNode.Parse(val) as JsonArray ?? throw new FormatException("where 需要 JSON 数组：[{\"column\":\"region\",\"op\":\"eq\",\"value\":\"east\"}]");
                    rows = new JsonObject { ["mode"] = "where", ["where"] = parsed.DeepClone() };
                    break;
                }
            case "pk":
                {
                    var parsed = JsonNode.Parse(val) as JsonArray ?? throw new FormatException("pk 需要 JSON 数组：[[\"east\",\"2026-01-01\"]]（单列主键可用标量）");
                    rows = new JsonObject { ["mode"] = "pk", ["values"] = parsed.DeepClone() };
                    break;
                }
            default:
                throw new FormatException("未知 rows.mode：" + mode);
        }
        b["scope"] = new JsonObject { ["columns"] = cols, ["rows"] = rows };
        var kind = Comp(BindingKindBox);
        if (kind == "text" && !string.IsNullOrWhiteSpace(BindingTemplateBox.Text)) b["template"] = BindingTemplateBox.Text;
        if (kind == "chart")
        {
            var roles = new JsonObject();
            if (!string.IsNullOrWhiteSpace(BindingXBox.Text)) roles["x"] = BindingXBox.Text.Trim();
            var ys = BindingYBox.Text.Split(',').Select(x => x.Trim()).Where(x => x.Length > 0).ToArray();
            if (ys.Length > 0)
            {
                var ya = new JsonArray();
                foreach (var y in ys) ya.Add(y);
                roles["y"] = ya;
            }
            if (!string.IsNullOrWhiteSpace(BindingSeriesBox.Text)) roles["series"] = BindingSeriesBox.Text.Trim();
            if (!string.IsNullOrWhiteSpace(BindingLabelBox.Text)) roles["label"] = BindingLabelBox.Text.Trim();
            b["roles"] = roles;
        }
        return b;
    }

    private static string ResolvedText(JsonObject resolved)
    {
        var sb = new StringBuilder();
        if (resolved["kind"] is not null) sb.AppendLine("kind=" + S(resolved["kind"]) + " · rows=" + S(resolved["row_count"]));
        if (resolved["text"] is JsonValue && S(resolved["text"]).Length > 0)
            sb.AppendLine("rendered text:\n" + S(resolved["text"]));
        if (resolved["table"] is JsonObject t)
        {
            sb.AppendLine("table columns=" + string.Join(",", (t["columns"] as JsonArray ?? new JsonArray()).Select(x => S(x))));
            if (t["display_rows"] is JsonArray dr)
            {
                foreach (var r in dr)
                {
                    if (r is JsonArray ra) sb.AppendLine("  | " + string.Join(" | ", ra.Select(x => S(x))));
                }
            }
        }
        if (resolved["chart"] is JsonObject c) sb.AppendLine("chart=" + c.ToJsonString());
        if (resolved["row_identities"] is JsonArray ids)
        {
            foreach (var x in ids)
            {
                if (x is JsonObject o) sb.AppendLine("  row_number=" + S(o["row_number"]) + " row_digest=" + Short(S(o["row_digest"])) + " pk=" + (o["pk"]?.ToJsonString() ?? "null"));
            }
        }
        return sb.ToString();
    }

    private void OnValidateBinding(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        try
        {
            var draft = BuildBindingDraft();
            var res = AppServices.Datasets.BindingValidate(draft);
            if (res.Result is JsonObject r)
            {
                BindingDigestText.Text = "valid=" + (Truth(r["valid"]) ? "true" : "false") + " · binding_digest=" + S(r["binding_digest"]) + " · rows=" + S(r["row_count"]);
                BindingPreviewText.Text = r["resolved"] is JsonObject rr ? ResolvedText(rr) : "";
                ShowIssues(BindingIssueList, r["issues"]);
                if (Truth(r["valid"])) { ErrorText.Text = ""; SetStatus("绑定合法且解析成功：可勾选确认后「保存绑定」。"); }
                else { ErrorText.Text = "绑定校验失败：看下方逐条 path/column/fix（列必须按名存在、行键必须存在、chart y 必须数值列）。"; SetStatus("绑定校验未通过。"); }
            }
            else
            {
                ErrorText.Text = Err(res);
            }
        }
        catch (Exception ex)
        {
            ErrorText.Text = "绑定草稿格式错误：" + ex.Message;
        }
    }

    private void OnSaveBinding(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才保存绑定；缺省零写入。"; return; }
        try
        {
            var draft = BuildBindingDraft();
            var res = AppServices.Datasets.BindingSave(draft, confirm);
            if (res.Result is JsonObject r && res.Ok)
            {
                BindingDigestText.Text = "binding_digest=" + S(r["binding_digest"]) + " · already=" + (Truth(r["already"]) ? "true" : "false") + " · path=" + S(r["path"]);
                ErrorText.Text = "";
                SetStatus("已保存绑定 " + S(r["id"]) + "；可「重装配 dry-run」看 output_digest，或用新数据集「换数据预览」。");
                RefreshBindings();
                RefreshSlots();
            }
            else
            {
                ErrorText.Text = Err(res);
                ShowIssues(BindingIssueList, res.Result?["issues"]);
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
        if (AppServices.Datasets is null) return;
        var slot = CurrentSlot();
        var ds = SwapDatasetBox.Text.Trim();
        if (slot.Length == 0 || ds.Length == 0) { ErrorText.Text = "换数据预览需要槽位（选中槽位或在「槽位 id」填）与新数据集 id。"; return; }
        var res = AppServices.Datasets.SwapPreview(slot, ds);
        if (res.Result is JsonObject r)
        {
            var oldO = r["old"] as JsonObject;
            var newO = r["new"] as JsonObject;
            var sb = new StringBuilder();
            sb.AppendLine("can_swap=" + (Truth(r["can_swap"]) ? "true" : "false") + " · contract_same=" + (Truth(r["contract_same"]) ? "true" : "false") + " · swap_digest=" + S(r["swap_digest"]));
            sb.AppendLine("旧 dataset_digest=" + (oldO is null ? "" : S(oldO["dataset_digest"])) + " · rows_digest=" + (oldO is null ? "" : S(oldO["rows_digest"])));
            sb.AppendLine("新 dataset_digest=" + (newO is null ? "" : S(newO["dataset_digest"])) + " · rows_digest=" + (newO is null ? "" : S(newO["rows_digest"])) + " · schema_digest=" + (newO is null ? "" : S(newO["schema_digest"])));
            if (r["bindings"] is JsonArray bs)
            {
                foreach (var b in bs)
                {
                    if (b is JsonObject bo) sb.AppendLine("  binding " + S(bo["id"]) + " · valid=" + (Truth(bo["valid"]) ? "true" : "false") + " · " + (bo["target"]?.ToJsonString() ?? ""));
                }
            }
            SwapResultText.Text = sb.ToString();
            ShowIssues(SwapIssueList, r["issues"]);
            ErrorText.Text = "";
            if (Truth(r["can_swap"])) SetStatus("可以换数据：同 schema 且绑定在新数据上全部解析成功；勾选确认后「应用换数据」。");
            else { SetStatus("不能换数据：看 SwapIssueList（异 schema 列差异 / 行键不存在等）；不会静默丢列或错配行。"); }
        }
        else
        {
            ErrorText.Text = Err(res);
        }
    }

    private void OnSwapApply(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才应用换数据；缺省零写入。"; return; }
        var slot = CurrentSlot();
        var ds = SwapDatasetBox.Text.Trim();
        if (slot.Length == 0 || ds.Length == 0) { ErrorText.Text = "应用换数据需要槽位与新数据集 id。"; return; }
        var res = AppServices.Datasets.SwapApply(slot, ds, confirm);
        if (res.Result is JsonObject r && res.Ok)
        {
            SwapResultText.Text = "applied · slot=" + S(r["slot"]) + " · dataset_digest=" + S(r["dataset_digest"]) + " · rows_digest=" + S(r["rows_digest"]) +
                " · schema_digest=" + S(r["schema_digest"]) + " · swap=" + S(r["id"]) + " · already=" + (Truth(r["already"]) ? "true" : "false") + " · history=" + S(r["path"]);
            ShowIssues(SwapIssueList, r["warnings"]);
            ErrorText.Text = "";
            SetStatus("已换数据：槽位指向新数据集；旧 dataset/旧产物仍按 digest 保留。点「重装配 dry-run」「保存产物」得到新 output_digest。");
            RefreshSlots();
            RefreshDatasets();
        }
        else
        {
            ErrorText.Text = Err(res);
            ShowIssues(SwapIssueList, res.Result?["issues"]);
        }
    }

    // ------------------------------------------------------------ reassemble / output / manifest

    private void OnReassemble(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        var slot = CurrentSlot();
        if (slot.Length == 0) { ErrorText.Text = "先在槽位列表选中一个槽位，或在「槽位 id」填值。"; return; }
        var compare = string.IsNullOrWhiteSpace(CompareOldBox.Text) ? null : CompareOldBox.Text.Trim();
        var res = AppServices.Datasets.Reassemble(slot, null, null, compare);
        if (res.Result is JsonObject r)
        {
            var ds = r["dataset"] as JsonObject;
            var sb = new StringBuilder();
            sb.AppendLine("ok=" + (Truth(r["ok"]) ? "true" : "false") + " · output_digest=" + S(r["output_digest"]));
            sb.AppendLine("dataset_id=" + (ds is null ? "" : S(ds["dataset_id"])) + " · dataset_digest=" + (ds is null ? "" : S(ds["dataset_digest"])) + " · rows_digest=" + (ds is null ? "" : S(ds["rows_digest"])) + " · schema_digest=" + (ds is null ? "" : S(ds["schema_digest"])));
            if (r["previous"] is JsonObject p) sb.AppendLine("previous dataset=" + S(p["dataset_id"]) + " · dataset_digest=" + S(p["dataset_digest"]) + " · output_digest=" + S(p["output_digest"]) + " · same_as_previous=" + (Truth(r["same_as_previous"]) ? "true" : "false"));
            if (r["rendered"] is JsonObject rn)
            {
                foreach (var kv in rn)
                {
                    if (kv.Value is JsonValue) sb.AppendLine("rendered[" + kv.Key + "] text:\n" + S(kv.Value));
                    else if (kv.Value is JsonObject t && t["columns"] is not null)
                    {
                        sb.AppendLine("rendered[" + kv.Key + "] table columns=" + string.Join(",", (t["columns"] as JsonArray ?? new JsonArray()).Select(x => S(x))));
                        if (t["display_rows"] is JsonArray dr) foreach (var row in dr) if (row is JsonArray ra) sb.AppendLine("  | " + string.Join(" | ", ra.Select(x => S(x))));
                    }
                    else sb.AppendLine("rendered[" + kv.Key + "]=" + (kv.Value?.ToJsonString() ?? ""));
                }
            }
            ReassembleText.Text = sb.ToString();
            OutputDigestText.Text = "output_digest=" + S(r["output_digest"]) + " · dataset_digest=" + (ds is null ? "" : S(ds["dataset_digest"])) + " · rows_digest=" + (ds is null ? "" : S(ds["rows_digest"]));
            ShowIssues(BindingIssueList, r["issues"]);
            ErrorText.Text = "";
            SetStatus(Truth(r["ok"]) ? "重装配完成（只读 dry-run）：output_digest 随 dataset/rows/binding/rendered 变化；勾选确认后可「保存产物」。" : "重装配失败：看 BindingIssueList 定位到绑定/行。");
        }
        else
        {
            ErrorText.Text = Err(res);
        }
    }

    private void OnSaveOutput(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm) { ErrorText.Text = "需勾选确认（需确认）后才保存产物；缺省零写入。"; return; }
        var slot = CurrentSlot();
        if (slot.Length == 0) { ErrorText.Text = "先选槽位/填入槽位 id。"; return; }
        var outRel = string.IsNullOrWhiteSpace(OutputOutBox.Text) ? null : OutputOutBox.Text.Trim();
        var res = AppServices.Datasets.OutputSave(slot, null, null, outRel, confirm);
        if (res.Result is JsonObject r && res.Ok)
        {
            OutputDigestText.Text = "output_digest=" + S(r["output_digest"]) + " · dataset_digest=" + S(r["dataset_digest"]) + " · rows_digest=" + S(r["rows_digest"]) + " · schema_digest=" + S(r["schema_digest"]);
            OutputResultText.Text = "已保存产物记录 " + S(r["path"]) + "（already=" + (Truth(r["already"]) ? "true" : "false") + "）" + (S(r["out"]).Length > 0 ? " · rendered 文件 " + S(r["out"]) : "");
            ErrorText.Text = "";
            SetStatus("已保存产物：按 output_digest 命名，旧产物不被覆盖；用「生成数据槽位清单」看全部产物与 digest。");
        }
        else
        {
            ErrorText.Text = Err(res);
        }
    }

    private void OnManifest(object sender, RoutedEventArgs e)
    {
        if (AppServices.Datasets is null) return;
        var res = AppServices.Datasets.Manifest();
        if (res.Result is JsonObject r)
        {
            var sb = new StringBuilder();
            sb.AppendLine("manifest_digest=" + S(r["manifest_digest"]) + " · count=" + S(r["count"]) + " · invalid=" + ((r["invalid"] as JsonArray)?.Count ?? 0));
            sb.AppendLine("contracts=" + ((r["contracts"] as JsonArray)?.Count ?? 0) + " · datasets=" + ((r["datasets"] as JsonArray)?.Count ?? 0) + " · slots=" + ((r["slots"] as JsonArray)?.Count ?? 0) + " · bindings=" + ((r["bindings"] as JsonArray)?.Count ?? 0) + " · outputs=" + ((r["outputs"] as JsonArray)?.Count ?? 0));
            if (r["datasets"] is JsonArray ds) foreach (var d in ds) if (d is JsonObject o) sb.AppendLine("dataset " + S(o["id"]) + " · slot=" + S(o["slot"]) + " · state=" + S(o["state"]) + " · dataset_digest=" + S(o["dataset_digest"]) + " · schema_digest=" + S(o["schema_digest"]) + " · rows_digest=" + S(o["rows_digest"]) + " · source_digest=" + S(o["source_digest"]));
            if (r["slots"] is JsonArray ss) foreach (var s in ss) if (s is JsonObject o) sb.AppendLine("slot " + S(o["id"]) + " · dataset_state=" + S(o["dataset_state"]) + " · bindings=" + S(o["bindings"]) + "(" + S(o["binding_state"]) + ") · stale=" + (Truth(o["stale"]) ? "true" : "false") + " · dataset_digest=" + S(o["dataset_digest"]));
            if (r["outputs"] is JsonArray os2) foreach (var o in os2) if (o is JsonObject oo) sb.AppendLine("output " + S(oo["output_digest"]) + " · slot=" + S(oo["slot"]) + " · dataset_digest=" + S(oo["dataset_digest"]) + " · rows_digest=" + S(oo["rows_digest"]));
            if (r["invalid"] is JsonArray inv && inv.Count > 0) foreach (var x in inv) if (x is JsonObject o) sb.AppendLine("invalid " + S(o["kind"]) + " · " + S(o["code"]) + " · " + S(o["path"]) + " : " + S(o["message"]));
            ManifestText.Text = sb.ToString();
            ErrorText.Text = "";
            SetStatus("清单已生成：数据集/槽位/绑定/产物 digest 与 manifest_digest 可复算；无数据的槽位 dataset_state=n/a。");
        }
        else
        {
            ErrorText.Text = Err(res);
        }
    }
}
