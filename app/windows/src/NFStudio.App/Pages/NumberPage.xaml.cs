using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Number;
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
/// A-02：读/展示/操作路径经 Domain/Number 的 typed view model；本页不再接触 JSON 节点。
/// </summary>
public sealed partial class NumberPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private NumberPageViewModel? _vm;
    private bool _loading;

    public NumberPage()
    {
        InitializeComponent();
    }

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

    private void ShowIssues(ListView lv, IReadOnlyList<NumberIssueView>? issues)
    {
        lv.Items.Clear();
        if (issues is null) return;
        // 文字化 code/path/message/fix；不只颜色，读屏可读。
        foreach (var issue in issues) lv.Items.Add(NumberText.IssueLine(issue));
    }

    private NumberPrecisionForm BuildPrecision() => new(
        PrecisionDecimalsBox.Text, Comp(PrecisionScaleBox), Comp(PrecisionRoundingBox), PrecisionGroupingCheck.IsChecked == true);

    private NumberFormulaForm FormulaForm() => new(
        Comp(OpBox), ColumnBox.Text, WhereBox.Text, Comp(SecondOpBox), SecondColumnBox.Text, SecondWhereBox.Text,
        TimeColumnBox.Text, Comp(GrainBox), OffsetBox.Text, UniquePeriodCheck.IsChecked == true,
        BuildPrecision(), RoundDecimalsBox.Text, Comp(RoundModeBox));

    /// <summary>从结构化控件构建受限公式 AST（不拼字符串表达式；不含任何 eval/script）。</summary>
    private NumberFormula BuildFormula() => NumberFormulaBuilder.Build(FormulaForm());

    private NumberFormula? BuildFormulaOrShowError()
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
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.Numbers?.Root ?? "(未就绪)") +
            " · 节点 <root>/computed-numbers/<num_id>.json；回溯快照 <root>/computed-number-traces/<num_id>-<computed_digest>.json（不可变保留）；数据集/契约/槽位在 V6-22 数据槽位页。只读本地、不联网。";
        LinksText.Text = "互操作：数据源/列/where/时间列来自 V6-22 数据集契约与槽位；换数据 nf dataset swap apply 后本页节点自动重算（旧值和旧 trace 保留，可 number-trace --value-digest 旧值查）；" +
            "V6-16 运行锁/V6-10 复现包可引用 value_digest/computed_digest；CLI nf number … 与 MCP 工具 number-* 同 digest；错误 NF-CALC-001..016 带 path/fix。";
        if (_svc.Numbers is null)
        {
            SetStatus("可复算数字服务未就绪：" + (_svc.Error ?? "请稍后重试"));
            return;
        }
        _vm = new NumberPageViewModel(_svc.Numbers);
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
        OutDirBox.Text = _vm.Root + Path.DirectorySeparatorChar + "number-render";
        SetStatus("就绪：填指标名/槽位/op/列/where → 校验公式（只读）→ 预览求值（只读）→ 勾选确认后保存 → 选中列表节点看回溯 → 用 {{num:<id>}} 模板渲染 md/html/docx。");
        RefreshNumbers();
    }


    // ------------------------------------------------------------ saved nodes

    private void RefreshNumbers()
    {
        if (_vm is null) return;
        _loading = true;
        NumberList.Items.Clear();
        var slot = SlotBox.Text.Trim();
        var call = _vm.List(slot.Length > 0 ? slot : null);
        if (call.Value is { Nodes: { } nodes })
        {
            foreach (var n in nodes) NumberList.Items.Add(NumberText.ListLine(n));
            SetStatus("可复算数字列表：count=" + call.Value.Count + "（只读）");
        }
        else
        {
            ErrorText.Text = Err(call.Response);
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
        if (_vm is null) return;
        var id = SelectedId(NumberList);
        if (id.Length == 0) return;
        var call = _vm.Show(id);
        if (call.Value is not { Found: true, Node: { } node })
        {
            ErrorText.Text = call.Value is null ? Err(call.Response) : "未找到可复算数字 " + id;
            return;
        }
        _loading = true;
        NameBox.Text = node.Name ?? "";
        SlotBox.Text = node.Slot ?? "";
        DatasetIdBox.Text = node.DatasetId ?? "";
        ColumnBox.Text = node.Formula?.Column ?? "";
        var res2 = ShowNodeResult(node, call.Value.Stale);
        _loading = false;
        SetStatus("已加载 " + id + " · " + res2);
    }

    private string ShowNodeResult(NumberNodeView node, bool? stale)
    {
        NumberDigestText.Text = NumberText.DigestLine(node);
        NumberResultText.Text = NumberText.ResultLine(node, stale);
        ErrorText.Text = "";
        return NumberText.NodeSummary(node, stale);
    }

    // ------------------------------------------------------------ read ops

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var f = BuildFormulaOrShowError();
        if (f is null) return;
        var slot = SlotBox.Text.Trim();
        var datasetId = DatasetIdBox.Text.Trim();
        var call = _vm.Validate(f, slot.Length > 0 ? slot : null, datasetId.Length > 0 ? datasetId : null, NameBox.Text.Trim());
        if (call.Response.Error is not null)
        {
            ErrorText.Text = Err(call.Response);
            return;
        }
        if (call.Value is not { } r) return;
        ShowIssues(IssueList, r.Issues);
        NumberDigestText.Text = NumberText.ValidateDigestText(r);
        ErrorText.Text = r.Valid == true ? "" : NumberText.ValidateErrorText(r);
        SetStatus(r.Valid == true ? "校验通过（只读）。" : "校验未通过（只读）：见问题列表。");
    }

    private void OnEval(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var f = BuildFormulaOrShowError();
        if (f is null) return;
        var slot = SlotBox.Text.Trim();
        var datasetId = DatasetIdBox.Text.Trim();
        var call = _vm.Eval(f, slot.Length > 0 ? slot : null, datasetId.Length > 0 ? datasetId : null, NameBox.Text.Trim());
        if (call.Response.Error is not null)
        {
            ErrorText.Text = Err(call.Response);
            IssueList.Items.Clear();
            SetStatus("求值失败，未产出数字。");
            return;
        }
        if (call.Value is { Node: { } node })
        {
            var id = node.Id ?? "";
            var summary = ShowNodeResult(node, false);
            ShowIssues(IssueList, call.Value.Issues);
            MarkdownTemplateBox.Text = "华东占比：{{num:" + id + "}}";
            SetStatus("求值成功（只读、未落盘）：" + summary + " · 可保存后用 {{num:" + id + "}} 渲染三格式。");
        }
    }

    private void OnTrace(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var id = SelectedId(NumberList);
        if (id.Length == 0)
        {
            ErrorText.Text = "先在列表选择一个可复算数字节点，再查看回溯 trace。";
            return;
        }
        var call = _vm.Trace(id);
        if (call.Response.Error is not null)
        {
            ErrorText.Text = Err(call.Response);
            return;
        }
        if (call.Value is not { } tr) return;
        TraceText.Text = NumberText.TraceText(tr);
        ErrorText.Text = "";
        SetStatus("回溯已加载（只读）：" + tr.NodeId + " · trace_digest=" + tr.TraceDigest);
    }

    private void OnRecompute(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var id = SelectedId(NumberList);
        if (id.Length == 0)
        {
            ErrorText.Text = "先在列表选择一个可复算数字节点，再重算预览。";
            return;
        }
        var shown = _vm.Show(id);
        if (shown.Value is not { Node: { } node })
        {
            ErrorText.Text = Err(shown.Response);
            return;
        }
        // 只读预览：用槽位当前（或 DatasetIdBox 指定）数据集重算，不落盘；dataset-swap apply 已自动更新节点时 stale=false。
        var datasetId = DatasetIdBox.Text.Trim();
        var call = _vm.EvalNode(node, node.Slot ?? "", datasetId.Length > 0 ? datasetId : null, node.Name ?? "");
        if (call.Response.Error is not null)
        {
            ErrorText.Text = Err(call.Response);
            SetStatus("重算失败（只读）：数据可能已变导致公式不成立；见错误 code/path/fix。");
            return;
        }
        if (call.Value is { Node: { } fresh })
        {
            var same = fresh.ComputedDigest == node.ComputedDigest;
            NumberResultText.Text = NumberText.RecomputeText(node, fresh, same);
            ErrorText.Text = "";
            SetStatus(same ? "重算结果与已保存节点一致。" : "数据已变：重算得到新值；nf dataset swap apply 会自动更新节点并保留旧值/旧 trace。");
        }
    }

    // ------------------------------------------------------------ write ops

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var f = BuildFormulaOrShowError();
        if (f is null) return;
        var name = NameBox.Text.Trim();
        var slot = SlotBox.Text.Trim();
        if (name.Length == 0 || slot.Length == 0)
        {
            ErrorText.Text = "NF-CALC-001 · 保存需要指标名 name 与槽位 slot · 修复指引：填写必填项";
            return;
        }
        var datasetId = DatasetIdBox.Text.Trim();
        var call = _vm.Save(f, name, slot, ConfirmCheck.IsChecked == true, datasetId.Length > 0 ? datasetId : null);
        if (call.Response.Error is not null)
        {
            ErrorText.Text = Err(call.Response);
            SetStatus("未保存（缺确认或公式/数据错误）：零写入。");
            return;
        }
        if (call.Value is { } r)
        {
            NumberDigestText.Text = NumberText.SaveDigestText(r);
            NumberResultText.Text = NumberText.SaveResultText(r);
            MarkdownTemplateBox.Text = "华东占比：{{num:" + r.Id + "}}";
            ErrorText.Text = "";
            RefreshNumbers();
            SetStatus("已保存 " + r.Id + "（already=" + NumberText.Bool(r.Already) + "）；旧 trace 快照保留。");
        }
    }

    private void OnRender(object sender, RoutedEventArgs e)
    {
        if (_vm is null) return;
        var md = MarkdownTemplateBox.Text ?? "";
        var outDir = OutDirBox.Text.Trim();
        if (outDir.Length == 0)
        {
            ErrorText.Text = "NF-CALC-014 · 渲染需要输出目录 out_dir · 修复指引：填写 OutDirBox";
            return;
        }
        var datasetId = DatasetIdBox.Text.Trim();
        var call = _vm.Render(md, outDir, ConfirmCheck.IsChecked == true, datasetId.Length > 0 ? datasetId : null);
        if (call.Response.Error is not null)
        {
            ErrorText.Text = Err(call.Response);
            SetStatus("渲染失败：未写文件（缺确认/占位符非法/节点 stale 等，见错误）。");
            return;
        }
        if (call.Value is not { } r) return;
        RenderResultText.Text = NumberText.RenderText(r);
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
        if (_vm is null || _svc.Numbers is null) { ErrorText.Text = "数字服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        if (!int.TryParse(QuantityDecimalsBox.Text.Trim(), out var decimals)) decimals = -1;
        var locale = Cb(QuantityLocaleBox);
        var rounding = Cb(QuantityRoundingBox);
        var scale = Cb(QuantityScaleBox);
        var res = _svc.Numbers.QuantityValidate(QuantityValueBox.Text.Trim(), QuantityUnitBox.Text.Trim(), decimals, rounding, scale, locale);
        if (res.Error is not null)
        {
            ErrorText.Text = Err(res);
            QuantityResultText.Text = "";
            QuantityDigestText.Text = "";
            QuantityParseText.Text = "";
            SetStatus("quantity 校验失败：未生成 display（见错误 code/path/fix）。");
            return;
        }
        var call = _vm.QuantityValidate(res);
        if (call.Value is not { Quantity: { } q }) return;
        var display = q.Display ?? "";
        _quantityPreviewDisplay = display;
        _quantityPreviewId = q.Id ?? "";
        QuantityDisplayBox.Text = display;
        QuantityResultText.Text = "display=" + display + " · value=" + q.Value + " · unit=" + q.Unit + " · dimension=" + q.Dimension + " · locale=" + q.Locale;
        QuantityDigestText.Text = "id=" + _quantityPreviewId + " · value_digest=" + q.ValueDigest + " · display_digest=" + q.DisplayDigest + " · precision=" + NumberText.NodeText(q.Precision);
        QuantityParseText.Text = "";
        ErrorText.Text = "";
        SetStatus("quantity 预览已更新（只读）：切 locale 只改 display/display_digest，不改 canonical value/value_digest。");
    }

    private void OnQuantityParse(object sender, RoutedEventArgs e)
    {
        if (_vm is null || _svc.Numbers is null) { ErrorText.Text = "数字服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var display = QuantityDisplayBox.Text;
        if (string.IsNullOrWhiteSpace(display)) display = _quantityPreviewDisplay;
        var res = _svc.Numbers.QuantityParse(display, Cb(QuantityLocaleBox), Cb(QuantityRoundingBox), Cb(QuantityScaleBox));
        if (res.Error is not null)
        {
            ErrorText.Text = Err(res);
            QuantityParseText.Text = "";
            SetStatus("round-trip 解析失败：display 不是该 locale 的 canonical 显示串（见错误 code/path/fix）。");
            return;
        }
        var call = _vm.QuantityParse(res);
        if (call.Value is not { Quantity: { } q }) return;
        var sameId = _quantityPreviewId.Length == 0 || _quantityPreviewId == (q.Id ?? "");
        QuantityParseText.Text = "round-trip display_equal=" + NumberText.CapitalBool(call.Value.Roundtrip?.DisplayEqual == true) + " · value=" + q.Value + " · unit=" + q.Unit + " · precision=" + NumberText.NodeText(q.Precision) + " · id=" + q.Id + " · 与预览同值/同单位/同精度/同摘要=" + NumberText.CapitalBool(sameId) + " · value_digest=" + q.ValueDigest + " · display_digest=" + q.DisplayDigest;
        ErrorText.Text = "";
        SetStatus(sameId ? "round-trip 通过：解析回同 value/unit/precision 且摘要一致。" : "round-trip 解析成功，但与当前预览节点不同（locale/精度不同属预期）。");
    }
}
