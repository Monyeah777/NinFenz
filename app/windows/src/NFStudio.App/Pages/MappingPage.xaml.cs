using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-28 数据输入映射表（nf-input-mapping/1）Studio 页：映射预设列表/source→target 表/版本/digest →
/// 映射草稿校验与保存（需确认）→ 选预设预览/应用 CSV/JSON（V6-22 同一校验/digest；错列带 source/target/path/fix/suggestion；
/// 模板默认映射可见可覆盖）→ 生产单输入映射档案归档/复核（draft；旧单不变）。
/// 不在 C# 另造 schema/摘要/校验规则：全部经 MappingService 走同一 Rust 核心 op，与 CLI/MCP 同 digest。
/// 键盘可达（Tab/Enter：列表回车加载/加载详情）、AutomationProperties.Name、LiveSetting 读屏；状态/错误用文字表达、不只颜色。
/// UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// </summary>
public sealed partial class MappingPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private bool _loading;

    public MappingPage()
    {
        InitializeComponent();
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

    private void ShowIssues(ListView lv, JsonNode? arr)
    {
        lv.Items.Clear();
        if (arr is not JsonArray a) return;
        foreach (var it in a)
        {
            if (it is not JsonObject o) continue;
            var src = S(o["source_column"]);
            var tgt = S(o["target_column"]);
            var map = (src.Length > 0 || tgt.Length > 0) ? " [source=" + src + " → target=" + tgt + "]" : "";
            var sug = S(o["suggestion"]);
            lv.Items.Add("[" + S(o["code"]) + "] " + S(o["path"]) + map + " : " + S(o["message"]) + " → 修复：" + S(o["fix"]) + (sug.Length > 0 ? " · 建议：" + sug : ""));
        }
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.Mappings?.Root ?? "(未就绪)") +
            " · 预设 <root>/input-mappings/<id>@<version>.json（历史）+ <id>.json（最新）；数据集 datasets/<id>.json 的 input_mapping；生产单 orders/<po_id>.json 的 input_mappings。只读本地、不联网。";
        if (_svc.Mappings is null)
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
        if (_svc.Mappings is null) return;
        _loading = true;
        MappingList.Items.Clear();
        var res = _svc.Mappings.List();
        if (res.Result is JsonObject r && r["mappings"] is JsonArray ms)
        {
            foreach (var m in ms)
            {
                if (m is not JsonObject o) continue;
                MappingList.Items.Add(S(o["id"]) + "@" + S(o["version"]) + " · " + S(o["name"]) + " · contract=" + S(o["contract_id"]) +
                    " · format=" + S(o["format"]) + " · extra=" + S(o["extra_columns"]) + " · columns=" + S(o["column_count"]) +
                    " · digest=" + Short(S(o["mapping_digest"])) + " · versions=" + (o["versions"] is JsonArray vs ? vs.Count : 0));
            }
            SetStatus("映射预设列表：count=" + ms.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(res);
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
        if (_svc.Mappings is null) return;
        var id = SelectedMappingId();
        if (id.Length == 0) { SetStatus("请先选预设或填 mapping id"); return; }
        var res = _svc.Mappings.Show(id, IntOf(MappingVersionBox.Text));
        if (res.Result is JsonObject r && Truth(r["found"]))
        {
            var doc = r["mapping"] as JsonObject;
            var lines = new List<string>
            {
                "预设 " + S(r["mapping_id"]) + "@" + S(r["mapping_version"]) + " · " + S(r["mapping_name"]) + " · digest_ok=" + Truth(r["digest_ok"]),
                "contract=" + S(r["contract_id"]) + "@" + S(r["contract_version"]) + " · contract_digest=" + S(r["contract_digest"]),
                "format=" + S(r["format"]) + " · extra_columns=" + S(r["extra_columns"]) + " · path=" + S(r["path"]),
                "source→target 表：",
            };
            if (r["mapping_columns"] is JsonArray cols)
            {
                foreach (var c in cols)
                {
                    if (c is not JsonObject o) continue;
                    lines.Add("  " + S(o["source"]) + " → " + S(o["target"]) + " (" + S(o["type"]) + (Truth(o["required"]) ? ", required" : "") + ")");
                }
            }
            if (r["versions"] is JsonArray vers)
            {
                var vs = new List<string>();
                foreach (var v in vers) if (v is JsonObject vo) vs.Add("v" + S(vo["version"]) + "(" + Short(S(vo["mapping_digest"])) + ")");
                lines.Add("versions: " + string.Join(", ", vs));
            }
            MappingDetailText.Text = string.Join("\n", lines);
            DigestText.Text = "mapping_digest=" + S(r["mapping_digest"]) + " · contract_digest=" + S(r["contract_digest"]);
            if (doc is not null) MappingJsonBox.Text = doc.ToJsonString();
            ShowIssues(IssueList, r["issues"]);
            SetStatus("已加载预设详情（只读）");
        }
        else if (res.Ok && res.Result is JsonObject nf && !Truth(nf["found"]))
        {
            MappingDetailText.Text = "未找到预设 " + id + "；已有=" + (nf["available_ids"]?.ToJsonString() ?? "[]");
            SetStatus("未找到预设");
        }
        else
        {
            ErrorText.Text = Err(res);
            ShowIssues(IssueList, res.Result?["issues"]);
        }
    }

    private JsonObject? ParseDraft(out string error)
    {
        error = "";
        try
        {
            var node = JsonNode.Parse(MappingJsonBox.Text ?? "");
            if (node is JsonObject o) return o;
            error = "mapping 草稿必须是 JSON object";
            return null;
        }
        catch (Exception ex)
        {
            error = "mapping JSON 解析失败：" + ex.Message;
            return null;
        }
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (_svc.Mappings is null) return;
        var draft = ParseDraft(out var perr);
        if (draft is null) { ErrorText.Text = perr; return; }
        var res = _svc.Mappings.Validate(draft);
        if (res.Result is JsonObject r)
        {
            ShowIssues(IssueList, r["issues"]);
            DigestText.Text = "valid=" + Truth(r["valid"]) + " · mapping_digest=" + S(r["mapping_digest"]) + " · contract_digest=" + S(r["contract_digest"]);
            SetStatus("校验映射：" + (Truth(r["valid"]) ? "通过（target 属于契约/required 全映射/唯一）" : "未通过，见问题列表"));
        }
        else
        {
            ErrorText.Text = Err(res);
        }
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_svc.Mappings is null) return;
        var draft = ParseDraft(out var perr);
        if (draft is null) { ErrorText.Text = perr; return; }
        var res = _svc.Mappings.Save(draft, ConfirmCheck.IsChecked == true);
        if (res.Ok && res.Result is JsonObject r)
        {
            DigestText.Text = "saved=" + S(r["mapping_id"]) + "@" + S(r["mapping_version"]) + " · already=" + Truth(r["already"]) + " · mapping_digest=" + S(r["mapping_digest"]);
            SetStatus("已保存映射预设（旧版本保留可查；改映射要升版本）");
            ShowIssues(IssueList, r["issues"]);
            RefreshList();
        }
        else
        {
            ErrorText.Text = Err(res);
            ShowIssues(IssueList, res.Result?["issues"]);
            SetStatus("保存被拒（缺确认/版本冲突/契约不符等），零副作用");
        }
    }

    private void RenderPreview(CoreResponse res)
    {
        if (res.Result is JsonObject r)
        {
            ShowIssues(IssueList, r["issues"]);
            DigestText.Text = "mapping_digest=" + S(r["mapping_digest"]) + " · mapping_source=" + S(r["mapping_source"]) +
                " · overridden=" + Truth(r["mapping_overridden"]) + " · source_header_digest=" + S(r["source_header_digest"]) +
                " · dataset_digest=" + S(r["dataset_digest"]) + " · rows_digest=" + S(r["rows_digest"]);
            var lines = new List<string>
            {
                "action=" + S(r["action"]) + " · ok=" + Truth(r["ok"]) + " · mapping=" + S(r["mapping_id"]) + "@" + S(r["mapping_version"]) +
                    " (" + S(r["mapping_source"]) + ") · default=" + (r["default_mapping"]?.ToJsonString() ?? "null"),
                "contract=" + S(r["contract_id"]) + "@" + S(r["contract_version"]) + " · format=" + S(r["format"]) + " · extra_columns=" + S(r["extra_columns"]) +
                    " · rows=" + S(r["row_count"]) + " · dataset_id=" + S(r["id"]),
            };
            if (r["mapping_columns"] is JsonArray cols)
            {
                foreach (var c in cols)
                {
                    if (c is not JsonObject o) continue;
                    lines.Add("  " + S(o["source"]) + " → " + S(o["target"]) + " (" + S(o["type"]) + (Truth(o["required"]) ? ", required" : "") + ")");
                }
            }
            if (r["extras_ignored"] is JsonArray ex) lines.Add("extras_ignored=" + ex.ToJsonString());
            OutputText.Text = string.Join("\n", lines);
            SetStatus(Truth(r["valid"]) ? "映射结果有效（V6-22 校验通过）" : "映射结果无效/错列，见问题列表（不落盘）");
        }
        else
        {
            ErrorText.Text = Err(res);
        }
    }

    private string SourceName()
    {
        var sn = SourceNameBox.Text.Trim();
        return sn.Length > 0 ? sn : "data." + Comp(FormatBox);
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        if (_svc.Mappings is null) return;
        var res = _svc.Mappings.Preview(DataTextBox.Text, Comp(FormatBox), SourceName(),
            SelectedMappingId(), IntOf(MappingVersionBox.Text), SlotBox.Text.Trim(),
            null, null, DefaultMappingIdBox.Text.Trim(), IntOf(DefaultMappingVersionBox.Text));
        RenderPreview(res);
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (_svc.Mappings is null) return;
        var res = _svc.Mappings.Apply(DataTextBox.Text, Comp(FormatBox), SourceName(), SlotBox.Text.Trim(),
            SelectedMappingId(), IntOf(MappingVersionBox.Text), null, null,
            DefaultMappingIdBox.Text.Trim(), IntOf(DefaultMappingVersionBox.Text), ConfirmCheck.IsChecked == true);
        if (res.Ok)
        {
            RenderPreview(res);
            SetStatus("已应用映射并导入数据集；映射快照/digest 已归档到 dataset.input_mapping（改映射不改旧 dataset）");
        }
        else
        {
            ErrorText.Text = Err(res);
            if (res.Result is not null) RenderPreview(res);
            SetStatus("应用失败：未产生成功 dataset（错列/类型错/缺确认等），见问题列表");
        }
    }

    private (string path, JsonObject? order, string raw) ReadOrder()
    {
        var id = OrderIdBox.Text.Trim();
        if (id.Length == 0) { SetStatus("请先填生产单 id（po_...）"); return ("", null, ""); }
        if (!id.StartsWith("po_", StringComparison.Ordinal) || id.IndexOfAny(new[] { '/', '\\', '.' }) >= 0) // SR-08：禁止 .. 穿越
        { SetStatus("生产单 id 不合法（必须 po_ 开头，不能含 / \\ .）"); return ("", null, ""); }
        var root = _svc.Mappings?.Root ?? "";
        var path = Path.Combine(root, "orders", id + ".json");
        if (!File.Exists(path)) { SetStatus("生产单不存在：" + path); return (path, null, ""); }
        try
        {
            var raw = File.ReadAllText(path);
            return (path, JsonNode.Parse(raw) as JsonObject, raw);
        }
        catch (Exception ex)
        {
            ErrorText.Text = "读取生产单失败：" + ex.Message;
            return (path, null, "");
        }
    }

    private void OnArchive(object sender, RoutedEventArgs e)
    {
        if (_svc.Mappings is null) return;
        var (path, order, raw) = ReadOrder();
        if (order is null) return;
        var res = _svc.Mappings.Archive(order, SelectedMappingId(), IntOf(MappingVersionBox.Text), SlotBox.Text.Trim(),
            DatasetIdBox.Text.Trim(), null, ConfirmCheck.IsChecked == true, null, null);
        if (res.Ok && res.Result is JsonObject r && r["order"] is JsonObject updated)
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path).Require());
            // SR-22：只有订单文件仍是刚读取的版本才原子写回，否则报告冲突不覆盖。
            if (!AtomicFile.WriteAllTextIfUnchanged(path, raw, updated.ToJsonString(new JsonSerializerOptions { WriteIndented = true })))
            {
                ErrorText.Text = "生产单已被其他窗口或进程修改；归档未写回，请重新加载";
                SetStatus("归档写回冲突：未覆盖他人的更新");
                return;
            }
            DigestText.Text = "archived " + S(r["mapping_id"]) + "@" + S(r["mapping_version"]) + " · already=" + Truth(r["already"]) + " · mapping_digest=" + S(r["mapping_digest"]);
            OrderText.Text = "archive: slot=" + S(r["slot"]) + " · mapping_digest=" + S(r["mapping_digest"]) + " · dataset_id=" + S(r["archive"]?["dataset_id"]) + " · source_header_digest=" + S(r["archive"]?["source_header_digest"]);
            SetStatus("已归档映射快照到生产单 input_mappings（仅 draft；旧单不变）");
        }
        else
        {
            ErrorText.Text = Err(res);
            ShowIssues(IssueList, res.Result?["issues"]);
        }
    }

    private void OnOrderView(object sender, RoutedEventArgs e)
    {
        if (_svc.Mappings is null) return;
        var (_path, order, _raw) = ReadOrder();
        if (order is null) return;
        var res = _svc.Mappings.OrderView(order);
        if (res.Result is JsonObject r)
        {
            ShowIssues(IssueList, r["issues"]);
            var lines = new List<string>
            {
                "order=" + S(r["order_id"]) + " · revision=" + S(r["order_revision"]) + " · state=" + S(r["order_state"]) +
                    " · count=" + S(r["count"]) + " · legacy_without_mapping=" + Truth(r["legacy_without_mapping"]),
            };
            if (r["entries"] is JsonArray es)
            {
                foreach (var entry in es)
                {
                    if (entry is not JsonObject o) continue;
                    lines.Add("  slot=" + S(o["slot"]) + " · " + S(o["mapping_id"]) + "@" + S(o["mapping_version"]) + " · state=" + S(o["state"]) +
                        " · mapping_digest=" + S(o["mapping_digest"]) + " · digest_ok=" + Truth(o["digest_ok"]) + " · dataset_id=" + S(o["dataset_id"]));
                    if (o["mapping_columns"] is JsonArray cs)
                    {
                        var pairs = new List<string>();
                        foreach (var c in cs) if (c is JsonObject co) pairs.Add(S(co["source"]) + "→" + S(co["target"]));
                        lines.Add("    " + string.Join("; ", pairs));
                    }
                }
            }
            if (r["slots_without_mapping"] is JsonArray sw && sw.Count > 0) lines.Add("slots_without_mapping=" + sw.ToJsonString());
            OrderText.Text = string.Join("\n", lines);
            SetStatus(Truth(r["valid"]) ? "订单档案映射快照复核通过（旧单旧 digest 可复算）" : "订单档案复核失败，见问题列表");
        }
        else
        {
            ErrorText.Text = Err(res);
        }
    }
}
