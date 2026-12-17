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
/// V6-23 可复算数字（nf-computed-number/1）Studio 页：
/// 结构化公式 builder（op 白名单 + 列 + where + 第二子表达式/期间 + precision）→ 校验（issues 带 code/path/fix）
/// → 只读求值预览（result value/display、recomputable、formula_digest/value_digest/computed_digest）
/// → 保存节点（需勾选确认；幂等 already；旧 trace 快照保留）→ 回溯面板（公式/列/过滤/期间/行计数/null 计数/dataset digest）
/// → 重算预览（数据换版后；dataset-swap apply 会自动重算槽位节点）→ 同一 AST 渲染 md/html/docx（同一显示串）。
/// 不在 C# 另造求值/舍入/摘要规则：全部经 NumberService 走同一 Rust 核心 op，与 CLI/MCP 同 digest。
/// 键盘可达（Tab/Enter：列表回车加载）、AutomationProperties.Name、LiveSetting 读屏；状态/错误用文字表达、不只颜色。
/// 公式无字符串 eval/脚本；formula_text 只做展示。UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// </summary>
public sealed partial class NumberPage : Page
{
    private bool _loading;

    public NumberPage()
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

    private static string SelectedId(ListView lv)
    {
        var s = (lv.SelectedItem?.ToString() ?? "").Trim();
        if (s.Length == 0) return "";
        return s.Split(' ')[0].Trim();
    }

    private void SetStatus(string s) => StatusText.Text = s;

    private void ShowIssues(ListView lv, JsonNode? arr)
    {
        lv.Items.Clear();
        if (arr is not JsonArray a) return;
        foreach (var it in a)
        {
            if (it is not JsonObject o) continue;
            // 文字化 code/path/message/fix；不只颜色，读屏可读。
            lv.Items.Add("[" + S(o["code"]) + "] " + S(o["path"]) + " : " + S(o["message"]) + " → 修复：" + S(o["fix"]));
        }
    }

    private static int IntOf(string? s, int fallback) =>
        int.TryParse((s ?? "").Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out var v) ? v : fallback;

    private static JsonObject? ParseWhere(TextBox box, string label)
    {
        var t = (box.Text ?? "").Trim();
        if (t.Length == 0) return null;
        try
        {
            if (JsonNode.Parse(t) is JsonObject o) return (JsonObject)o.DeepClone();
        }
        catch (JsonException)
        {
        }
        throw new FormatException("where 不是合法 JSON 对象：" + label + "（只能写静态等值过滤，如 {\"region\":\"east\"}）");
    }

    private static JsonObject Agg(string op, string? column, JsonObject? where)
    {
        var a = new JsonObject { ["op"] = op };
        if (!string.IsNullOrWhiteSpace(column)) a["column"] = column!.Trim();
        if (where is not null && where.Count > 0) a["where"] = where.DeepClone();
        return a;
    }

    private JsonObject BuildPrecision()
    {
        var p = new JsonObject
        {
            ["decimals"] = IntOf(PrecisionDecimalsBox.Text, 1),
            ["scale"] = Comp(PrecisionScaleBox),
            ["rounding"] = Comp(PrecisionRoundingBox),
            ["grouping"] = PrecisionGroupingCheck.IsChecked == true,
        };
        return p;
    }

    /// <summary>从结构化控件构建受限公式 AST（不拼字符串表达式；不含任何 eval/script）。</summary>
    private JsonObject BuildFormula()
    {
        var op = Comp(OpBox);
        var col = ColumnBox.Text.Trim();
        var where = ParseWhere(WhereBox, "where");
        var secondWhere = ParseWhere(SecondWhereBox, "第二 where");
        var p = BuildPrecision();
        if (op == "sum" || op == "avg" || op == "min" || op == "max")
        {
            if (col.Length == 0) throw new FormatException(op + " 需要 column（integer/number 数值列）");
            var f = Agg(op, col, where);
            f["precision"] = p;
            return f;
        }
        if (op == "count")
        {
            var f = Agg("count", col.Length == 0 ? null : col, where);
            f["precision"] = p;
            return f;
        }
        var subOp = Comp(SecondOpBox);
        if (op == "ratio")
        {
            var denCol = SecondColumnBox.Text.Trim();
            if (col.Length == 0 || denCol.Length == 0) throw new FormatException("ratio 需要主列（分子）与第二列（分母）");
            return new JsonObject
            {
                ["op"] = "ratio",
                ["numerator"] = Agg(subOp, col, where),
                ["denominator"] = Agg(subOp, denCol, secondWhere),
                ["precision"] = p,
            };
        }
        if (op == "percent" || op == "round")
        {
            if (col.Length == 0) throw new FormatException(op + " 需要主列 column（其值做子聚合）");
            var f = new JsonObject { ["op"] = op, ["value"] = Agg(subOp, col, where), ["precision"] = p };
            if (op == "round")
            {
                f["decimals"] = IntOf(RoundDecimalsBox.Text, 2);
                f["mode"] = Comp(RoundModeBox);
            }
            return f;
        }
        if (op == "growth")
        {
            var prevCol = SecondColumnBox.Text.Trim();
            if (col.Length == 0 || prevCol.Length == 0) throw new FormatException("growth 需要主列（value）与第二列（previous）");
            return new JsonObject
            {
                ["op"] = "growth",
                ["value"] = Agg(subOp, col, where),
                ["previous"] = Agg(subOp, prevCol, secondWhere),
                ["precision"] = p,
            };
        }
        if (op == "yoy")
        {
            if (col.Length == 0) throw new FormatException("yoy 需要主列 column（指标聚合列）");
            var tc = TimeColumnBox.Text.Trim();
            if (tc.Length == 0) throw new FormatException("yoy 需要 time_column（date 列，如 month）");
            var f = new JsonObject
            {
                ["op"] = "yoy",
                ["metric"] = Agg(subOp, col, null),
                ["time_column"] = tc,
                ["grain"] = Comp(GrainBox),
                ["offset"] = Math.Max(1, IntOf(OffsetBox.Text, 1)),
                ["precision"] = p,
            };
            if (where is not null && where.Count > 0) f["where"] = where.DeepClone();
            if (UniquePeriodCheck.IsChecked == true) f["require_unique_period"] = true;
            return f;
        }
        throw new FormatException("未知 op：" + op);
    }

    private JsonObject? BuildFormulaOrShowError()
    {
        try
        {
            return BuildFormula();
        }
        catch (FormatException ex)
        {
            ErrorText.Text = "NF-CALC-001 · " + ex.Message + " · 修复指引：按结构化 builder 补全必填项（op/列/where/期间/精度）";
            SetStatus("公式未构建：请修正 builder 字段。");
            return null;
        }
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Numbers?.Root ?? "(未就绪)") +
            " · 节点 <root>/computed-numbers/<num_id>.json；回溯快照 <root>/computed-number-traces/<num_id>-<computed_digest>.json（不可变保留）；数据集/契约/槽位在 V6-22 数据槽位页。只读本地、不联网。";
        LinksText.Text = "互操作：数据源/列/where/时间列来自 V6-22 数据集契约与槽位；换数据 nf dataset swap apply 后本页节点自动重算（旧值和旧 trace 保留，可 number-trace --value-digest 旧值查）；" +
            "V6-16 运行锁/V6-10 复现包可引用 value_digest/computed_digest；CLI nf number … 与 MCP 工具 number-* 同 digest；错误 NF-CALC-001..016 带 path/fix。";
        if (AppServices.Numbers is null)
        {
            SetStatus("可复算数字服务未就绪：" + (AppServices.Error ?? "请稍后重试"));
            return;
        }
        OpBox.SelectedIndex = 0;
        SecondOpBox.SelectedIndex = 0;
        NameBox.Text = "east_share";
        SlotBox.Text = "sales";
        ColumnBox.Text = "amount";
        WhereBox.Text = "{\"region\":\"east\"}";
        SecondColumnBox.Text = "amount";
        TimeColumnBox.Text = "month";
        PrecisionDecimalsBox.Text = "1";
        PrecisionScaleBox.SelectedIndex = 1;
        MarkdownTemplateBox.Text = "华东占比：{{num:}}";
        OutDirBox.Text = AppServices.Numbers.Root + Path.DirectorySeparatorChar + "number-render";
        SetStatus("就绪：填指标名/槽位/op/列/where → 校验公式（只读）→ 预览求值（只读）→ 勾选确认后保存 → 选中列表节点看回溯 → 用 {{num:<id>}} 模板渲染 md/html/docx。");
        RefreshNumbers();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    // ------------------------------------------------------------ saved nodes

    private void RefreshNumbers()
    {
        if (AppServices.Numbers is null) return;
        _loading = true;
        NumberList.Items.Clear();
        var res = AppServices.Numbers.List(SlotBox.Text.Trim().Length > 0 ? SlotBox.Text.Trim() : null);
        if (res.Result is JsonObject r && r["nodes"] is JsonArray nodes)
        {
            foreach (var n in nodes)
            {
                if (n is not JsonObject o) continue;
                var rr = o["result"] as JsonObject;
                NumberList.Items.Add(S(o["id"]) + " · " + S(o["name"]) + " · slot=" + S(o["slot"]) +
                    " · display=" + S(rr?["display"]) + " · value=" + S(rr?["value"]) +
                    " · stale=" + S(o["stale"]) +
                    " · value_digest=" + Short(S(o["value_digest"])) + " · computed_digest=" + Short(S(o["computed_digest"])));
            }
            SetStatus("可复算数字列表：count=" + nodes.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(res);
        }
        _loading = false;
    }

    private void OnRefreshNumbers(object sender, RoutedEventArgs e) => RefreshNumbers();

    private void OnNumberKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadSelectedNumber();
    }

    private void OnNumberSelected(object sender, SelectionChangedEventArgs e)
    {
        if (!_loading) LoadSelectedNumber();
    }

    private void LoadSelectedNumber()
    {
        if (AppServices.Numbers is null) return;
        var id = SelectedId(NumberList);
        if (id.Length == 0) return;
        var res = AppServices.Numbers.Show(id);
        if (res.Result is not JsonObject r || !Truth(r["found"]) || r["node"] is not JsonObject node)
        {
            ErrorText.Text = res.Result is JsonObject ? "未找到可复算数字 " + id : Err(res);
            return;
        }
        _loading = true;
        NameBox.Text = S(node["name"]);
        SlotBox.Text = S(node["slot"]);
        DatasetIdBox.Text = S(node["dataset_id"]);
        ColumnBox.Text = S(node["formula"]?["column"]);
        var res2 = ShowNodeResult(node, r["stale"]);
        _loading = false;
        SetStatus("已加载 " + id + " · " + res2);
    }

    private string ShowNodeResult(JsonObject node, JsonNode? stale)
    {
        var rr = node["result"] as JsonObject ?? new JsonObject();
        var deps = node["dependencies"] as JsonObject ?? new JsonObject();
        var digest = "formula_digest=" + S(node["formula_digest"]) + " · value_digest=" + S(node["value_digest"]) +
            " · computed_digest=" + S(node["computed_digest"]) + " · trace_digest=" + S(node["trace_digest"]) +
            " · dataset_digest=" + S(node["dataset_digest"]) + " · contract_digest=" + S(node["contract_digest"]);
        NumberDigestText.Text = digest;
        NumberResultText.Text = "recomputable=" + S(node["recomputable"]) + " · display=" + S(rr["display"]) +
            " · value=" + S(rr["value"]) + " · unit=" + S(node["unit"]) +
            " · formula=" + S(node["formula_text"]) + " · stale=" + S(stale) +
            " · rows_used=" + S(deps["rows_used"]) + " · null_rows=" + S(deps["null_rows"]) + " · rows_scanned=" + S(deps["rows_scanned"]);
        ErrorText.Text = "";
        return "display=" + S(rr["display"]) + " · value=" + S(rr["value"]) + " · " + digest;
    }

    // ------------------------------------------------------------ read ops

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (AppServices.Numbers is null) return;
        var f = BuildFormulaOrShowError();
        if (f is null) return;
        var res = AppServices.Numbers.Validate(f, SlotBox.Text.Trim().Length > 0 ? SlotBox.Text.Trim() : null,
            DatasetIdBox.Text.Trim().Length > 0 ? DatasetIdBox.Text.Trim() : null, NameBox.Text.Trim());
        if (res.Error is not null)
        {
            ErrorText.Text = Err(res);
            return;
        }
        if (res.Result is not JsonObject r) return;
        ShowIssues(IssueList, r["issues"]);
        var txt = "valid=" + S(r["valid"]) + " · evaluated=" + S(r["evaluated"]) + " · formula_digest=" + S(r["formula_digest"]) + " · formula=" + S(r["formula_text"]);
        if (r["result"] is JsonObject rr) txt += " · result=" + S(rr["display"]) + " (" + S(rr["value"]) + ")";
        NumberDigestText.Text = txt;
        ErrorText.Text = Truth(r["valid"]) ? "" : ("公式未通过校验：" + (r["error_count"]) + " 个问题，见下方列表（每条含 code/path/fix）");
        SetStatus(Truth(r["valid"]) ? "校验通过（只读）。" : "校验未通过（只读）：见问题列表。");
    }

    private void OnEval(object sender, RoutedEventArgs e)
    {
        if (AppServices.Numbers is null) return;
        var f = BuildFormulaOrShowError();
        if (f is null) return;
        var res = AppServices.Numbers.Eval(f, SlotBox.Text.Trim().Length > 0 ? SlotBox.Text.Trim() : null,
            DatasetIdBox.Text.Trim().Length > 0 ? DatasetIdBox.Text.Trim() : null, NameBox.Text.Trim());
        if (res.Error is not null)
        {
            ErrorText.Text = Err(res);
            IssueList.Items.Clear();
            SetStatus("求值失败，未产出数字。");
            return;
        }
        if (res.Result is JsonObject r && r["node"] is JsonObject node)
        {
            var id = S(node["id"]);
            var summary = ShowNodeResult(node, false);
            ShowIssues(IssueList, r["issue_list"]);
            MarkdownTemplateBox.Text = "华东占比：{{num:" + id + "}}";
            SetStatus("求值成功（只读、未落盘）：" + summary + " · 可保存后用 {{num:" + id + "}} 渲染三格式。");
        }
    }

    private void OnTrace(object sender, RoutedEventArgs e)
    {
        if (AppServices.Numbers is null) return;
        var id = SelectedId(NumberList);
        if (id.Length == 0)
        {
            ErrorText.Text = "先在列表选择一个可复算数字节点，再查看回溯 trace。";
            return;
        }
        var res = AppServices.Numbers.Trace(id);
        if (res.Error is not null)
        {
            ErrorText.Text = Err(res);
            return;
        }
        if (res.Result is not JsonObject tr) return;
        var ds = tr["dataset"] as JsonObject ?? new JsonObject();
        var lines = new List<string>
        {
            "回溯 " + S(tr["node_id"]) + " · " + S(tr["name"]) + " · slot=" + S(tr["slot"]),
            "formula: " + S(tr["formula_text"]),
            "formula_digest=" + S(tr["formula_digest"]) + " · value_digest=" + S(tr["value_digest"]) +
                " · computed_digest=" + S(tr["computed_digest"]) + " · trace_digest=" + S(tr["trace_digest"]),
            "dataset_id=" + S(ds["dataset_id"]) + " · dataset_digest=" + S(ds["dataset_digest"]) +
                " · contract_digest=" + S(ds["contract_digest"]) + " · rows_digest=" + S(ds["rows_digest"]) +
                " · row_count=" + S(ds["row_count"]),
            "rows_scanned=" + S(tr["rows_scanned"]) + " · rows_used=" + S(tr["rows_used"]) + " · null_rows=" + S(tr["null_rows"]),
            "result: display=" + S(tr["result"]?["display"]) + " · value=" + S(tr["result"]?["value"]) + " · unit=" + S(tr["unit"]),
        };
        if (tr["columns"] is JsonArray cols)
        {
            foreach (var c in cols)
            {
                if (c is JsonObject co) lines.Add("  column " + S(co["name"]) + ":" + S(co["type"]) + " roles=" + S(co["roles"]));
            }
        }
        if (tr["aggregates"] is JsonArray aggs)
        {
            foreach (var a in aggs)
            {
                if (a is not JsonObject ao) continue;
                lines.Add("  agg " + S(ao["path"]) + " · " + S(ao["op"]) + " column=" + S(ao["column"]) +
                    " where=" + S(ao["where"]) + " rows_matched=" + S(ao["rows_matched"]) + " rows_used=" + S(ao["rows_used"]) +
                    " null_rows=" + S(ao["null_rows"]) + (ao["period"] is null ? "" : " period=" + S(ao["period"])));
            }
        }
        if (tr["time"] is JsonObject tm) lines.Add("time: " + tm.ToJsonString());
        TraceText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        SetStatus("回溯已加载（只读）：" + S(tr["node_id"]) + " · trace_digest=" + S(tr["trace_digest"]));
    }

    private void OnRecompute(object sender, RoutedEventArgs e)
    {
        if (AppServices.Numbers is null) return;
        var id = SelectedId(NumberList);
        if (id.Length == 0)
        {
            ErrorText.Text = "先在列表选择一个可复算数字节点，再重算预览。";
            return;
        }
        var shown = AppServices.Numbers.Show(id);
        if (shown.Result is not JsonObject sr || sr["node"] is not JsonObject node)
        {
            ErrorText.Text = Err(shown);
            return;
        }
        // 只读预览：用槽位当前（或 DatasetIdBox 指定）数据集重算，不落盘；dataset-swap apply 已自动更新节点时 stale=false。
        var res = AppServices.Numbers.Eval(node, S(node["slot"]), DatasetIdBox.Text.Trim().Length > 0 ? DatasetIdBox.Text.Trim() : null, S(node["name"]));
        if (res.Error is not null)
        {
            ErrorText.Text = Err(res);
            SetStatus("重算失败（只读）：数据可能已变导致公式不成立；见错误 code/path/fix。");
            return;
        }
        if (res.Result is JsonObject r && r["node"] is JsonObject fresh)
        {
            var same = S(fresh["computed_digest"]) == S(node["computed_digest"]);
            NumberResultText.Text = "重算预览：display=" + S(fresh["result"]?["display"]) + " · value=" + S(fresh["result"]?["value"]) +
                " · same_as_saved=" + (same ? "true" : "false") + " · new_computed_digest=" + S(fresh["computed_digest"]) +
                " · old_computed_digest=" + S(node["computed_digest"]);
            ErrorText.Text = "";
            SetStatus(same ? "重算结果与已保存节点一致。" : "数据已变：重算得到新值；nf dataset swap apply 会自动更新节点并保留旧值/旧 trace。");
        }
    }

    // ------------------------------------------------------------ write ops

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (AppServices.Numbers is null) return;
        var f = BuildFormulaOrShowError();
        if (f is null) return;
        var name = NameBox.Text.Trim();
        var slot = SlotBox.Text.Trim();
        if (name.Length == 0 || slot.Length == 0)
        {
            ErrorText.Text = "NF-CALC-001 · 保存需要指标名 name 与槽位 slot · 修复指引：填写必填项";
            return;
        }
        var res = AppServices.Numbers.Save(f, name, slot, ConfirmCheck.IsChecked == true,
            DatasetIdBox.Text.Trim().Length > 0 ? DatasetIdBox.Text.Trim() : null);
        if (res.Error is not null)
        {
            ErrorText.Text = Err(res);
            SetStatus("未保存（缺确认或公式/数据错误）：零写入。");
            return;
        }
        if (res.Result is JsonObject r)
        {
            var rr = r["result"] as JsonObject;
            NumberDigestText.Text = "id=" + S(r["id"]) + " · already=" + S(r["already"]) + " · value_digest=" + S(r["value_digest"]) +
                " · formula_digest=" + S(r["formula_digest"]) + " · computed_digest=" + S(r["computed_digest"]) +
                " · dataset_digest=" + S(r["dataset_digest"]) + " · path=" + S(r["path"]);
            NumberResultText.Text = "recomputable=true · display=" + S(rr?["display"]) + " · value=" + S(rr?["value"]) +
                " · fresh_or_updated=" + S(r["already"]);
            MarkdownTemplateBox.Text = "华东占比：{{num:" + S(r["id"]) + "}}";
            ErrorText.Text = "";
            RefreshNumbers();
            SetStatus("已保存 " + S(r["id"]) + "（already=" + S(r["already"]) + "）；旧 trace 快照保留。");
        }
    }

    private void OnRender(object sender, RoutedEventArgs e)
    {
        if (AppServices.Numbers is null) return;
        var md = MarkdownTemplateBox.Text ?? "";
        var outDir = OutDirBox.Text.Trim();
        if (outDir.Length == 0)
        {
            ErrorText.Text = "NF-CALC-014 · 渲染需要输出目录 out_dir · 修复指引：填写 OutDirBox";
            return;
        }
        var res = AppServices.Numbers.Render(md, outDir, ConfirmCheck.IsChecked == true, null,
            "NF 可复算数字", DatasetIdBox.Text.Trim().Length > 0 ? DatasetIdBox.Text.Trim() : null);
        if (res.Error is not null)
        {
            ErrorText.Text = Err(res);
            SetStatus("渲染失败：未写文件（缺确认/占位符非法/节点 stale 等，见错误）。");
            return;
        }
        if (res.Result is not JsonObject r) return;
        var lines = new List<string> { "已渲染：formats=" + S(r["formats"]) + " · ast_digest=" + S(r["ast_digest"]) };
        if (r["files"] is JsonArray fs)
        {
            foreach (var f in fs)
            {
                if (f is JsonObject fo) lines.Add("  " + S(fo["format"]) + " → " + S(fo["name"]) + " · bytes=" + S(fo["bytes"]) + " · sha256=" + S(fo["sha256"]));
            }
        }
        if (r["computed"] is JsonArray cs)
        {
            foreach (var c in cs)
            {
                if (c is JsonObject co) lines.Add("  " + S(co["id"]) + " " + S(co["name"]) + " → display=" + S(co["display"]) + " · value=" + S(co["value"]) + " · value_digest=" + S(co["value_digest"]));
            }
        }
        lines.Add("三格式同 AST 同节点同显示串；manifest 记录 value/display/value_digest/formula_digest/computed_digest。");
        RenderResultText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        SetStatus("三格式渲染完成：md/html/docx 同一显示串。");
    }
    // ------------------------------------------------------------ V6-27 quantity / locale preview（只读；全部经 NumberService → 同一 Rust core op）

    private string _quantityPreviewDisplay = "";
    private string _quantityPreviewId = "";

    private static string Cb(ComboBox cb)
    {
        if (cb.SelectedItem is ComboBoxItem it) return it.Content?.ToString() ?? "";
        return cb.SelectedItem?.ToString() ?? "";
    }

    private void OnQuantityPreview(object sender, RoutedEventArgs e)
    {
        if (!int.TryParse(QuantityDecimalsBox.Text.Trim(), out var decimals)) decimals = -1;
        var locale = Cb(QuantityLocaleBox);
        var rounding = Cb(QuantityRoundingBox);
        var scale = Cb(QuantityScaleBox);
        var res = AppServices.Numbers.QuantityValidate(QuantityValueBox.Text.Trim(), QuantityUnitBox.Text.Trim(), decimals, rounding, scale, locale);
        if (res.Error is not null)
        {
            ErrorText.Text = Err(res);
            QuantityResultText.Text = "";
            QuantityDigestText.Text = "";
            QuantityParseText.Text = "";
            SetStatus("quantity 校验失败：未生成 display（见错误 code/path/fix）。");
            return;
        }
        if (res.Result is not JsonObject r || r["quantity"] is not JsonObject q) return;
        var display = S(q["display"]);
        _quantityPreviewDisplay = display;
        _quantityPreviewId = S(q["id"]);
        QuantityDisplayBox.Text = display;
        QuantityResultText.Text = "display=" + display + " · value=" + S(q["value"]) + " · unit=" + S(q["unit"]) + " · dimension=" + S(q["dimension"]) + " · locale=" + S(q["locale"]);
        QuantityDigestText.Text = "id=" + _quantityPreviewId + " · value_digest=" + S(q["value_digest"]) + " · display_digest=" + S(q["display_digest"]) + " · precision=" + S(q["precision"]);
        QuantityParseText.Text = "";
        ErrorText.Text = "";
        SetStatus("quantity 预览已更新（只读）：切 locale 只改 display/display_digest，不改 canonical value/value_digest。");
    }

    private void OnQuantityParse(object sender, RoutedEventArgs e)
    {
        var display = QuantityDisplayBox.Text;
        if (string.IsNullOrWhiteSpace(display)) display = _quantityPreviewDisplay;
        var res = AppServices.Numbers.QuantityParse(display, Cb(QuantityLocaleBox), Cb(QuantityRoundingBox), Cb(QuantityScaleBox));
        if (res.Error is not null)
        {
            ErrorText.Text = Err(res);
            QuantityParseText.Text = "";
            SetStatus("round-trip 解析失败：display 不是该 locale 的 canonical 显示串（见错误 code/path/fix）。");
            return;
        }
        if (res.Result is not JsonObject r || r["quantity"] is not JsonObject q) return;
        var sameId = _quantityPreviewId.Length == 0 || _quantityPreviewId == S(q["id"]);
        QuantityParseText.Text = "round-trip display_equal=" + Truth(r["roundtrip"]?["display_equal"]) + " · value=" + S(q["value"]) + " · unit=" + S(q["unit"]) + " · precision=" + S(q["precision"]) + " · id=" + S(q["id"]) + " · 与预览同值/同单位/同精度/同摘要=" + sameId + " · value_digest=" + S(q["value_digest"]) + " · display_digest=" + S(q["display_digest"]);
        ErrorText.Text = "";
        SetStatus(sameId ? "round-trip 通过：解析回同 value/unit/precision 且摘要一致。" : "round-trip 解析成功，但与当前预览节点不同（locale/精度不同属预期）。");
    }
}
