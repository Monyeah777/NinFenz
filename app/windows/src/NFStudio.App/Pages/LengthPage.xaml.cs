using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Length;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-25 长度预算槽位（nf-length-budget/1 + nf-length-check/1）Studio 页：
/// 模板预算加载 → 槽位内容实时输入（每次 TextChanged 调同一 core length-check）→ 文字化显示 used/min/max/remaining/over_by/under_by
/// 与「超 37 字 / 还差 12 字」→ 列表选中/回车/空格/按钮跳到对应槽位 → 模板预算编辑（需勾选确认，只改 slot.budget，不碰正文）。
/// 全部经 LengthService 走同一 Rust 核心 op，与 CLI/MCP 同 used/limits/issues/check_digest；不在 C# 另造计数规则。
/// 键盘可达、AutomationProperties.Name、LiveSetting 读屏；状态/错误用文字表达，不只颜色；无预算显示 n/a，不冒充通过。
/// A-02：读/展示/写入路径全部经 Domain/Length 的 typed view model/parser/text；页面不碰 JSON 节点。
/// UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// </summary>
public sealed partial class LengthPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private LengthPageViewModel? _vm;
    private LengthCheckReportView? _report;
    private string _specRel = "";
    private readonly Dictionary<string, TextBox> _slotBoxes = new();

    public LengthPage()
    {
        InitializeComponent();
    }

    private void SetStatus(string s) => StatusText.Text = s;
    private void SetError(string s) => ErrorText.Text = s;

    private void OnLoadSpec(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_vm is null) _vm = _svc.Length is null ? null : new LengthPageViewModel(_svc.Length);
        _specRel = (SpecPathBox.Text ?? "").Trim();
        LoadSpecFromDisk();
    }

    private void LoadSpecFromDisk()
    {
        SetError("");
        if (_vm is null) { SetError("长度服务未就绪。"); return; }
        var load = _vm.LoadSpec(_specRel);
        if (load.Error.Length > 0) { SetError(load.Error); return; }
        if (load.Value is not { } budget) { SetError(Err(load.Response)); return; }
        FillBudget(budget);
        RebuildSlotBoxes(budget);
        RunCheck();
        SetStatus("已加载模板预算（只读）：budget_digest=" + budget.BudgetDigest + " · 输入槽位内容即实时重算；无预算为 n/a，不冒充通过。");
    }

    private void FillBudget(LengthBudgetView b)
    {
        BudgetText.Text = LengthText.Budget(b);
    }

    private void RebuildSlotBoxes(LengthBudgetView budget)
    {
        var old = new Dictionary<string, string>();
        foreach (var kv in _slotBoxes)
            old[kv.Key] = kv.Value.Text ?? "";
        SlotsPanel.Children.Clear();
        _slotBoxes.Clear();
        var seen = new HashSet<string>();
        foreach (var s in budget.Slots)
        {
            var sid = s.SlotId;
            if (sid.Length == 0 || !seen.Add(sid)) continue;
            var tb = new TextBox
            {
                Header = "槽位 " + sid + " 内容（输入即实时计算；不自动截断）",
                TextWrapping = TextWrapping.Wrap,
                AcceptsReturn = true,
                MinHeight = 64,
                Tag = sid,
            };
            AutomationProperties.SetName(tb, "槽位 " + sid + " 内容：输入时调用同一核心 length-check 实时显示已用 上限 剩余 超多少或还差多少");
            if (old.TryGetValue(sid, out var oldText)) tb.Text = oldText;
            tb.TextChanged += OnSlotTextChanged;
            _slotBoxes[sid] = tb;
            SlotsPanel.Children.Add(tb);
        }
        if (_slotBoxes.Count == 0)
        {
            SlotsPanel.Children.Add(new TextBlock
            {
                Text = "该模板没有槽位级长度预算（可能只声明了章节/全篇预算或无预算 n/a）；无需输入槽位内容。",
                TextWrapping = TextWrapping.Wrap,
            });
        }
    }

    private Dictionary<string, string> CollectContents()
    {
        var o = new Dictionary<string, string>();
        foreach (var kv in _slotBoxes)
            o[kv.Key] = kv.Value.Text ?? "";
        return o;
    }

    private void OnSlotTextChanged(object sender, TextChangedEventArgs e)
    {
        if (_vm?.HasSpec == true) RunCheck();
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_vm?.HasSpec != true)
        {
            SetError("先点「加载模板预算（只读）」，再检查用量。");
            return;
        }
        RunCheck();
    }

    private void RunCheck()
    {
        if (_vm is null || !_vm.HasSpec) return;
        var call = _vm.Check(CollectContents());
        if (call.Value is { } r)
            FillReport(r);
        else
            SetError(Err(call.Response));
    }

    private void FillReport(LengthCheckReportView r)
    {
        _report = r;
        SummaryText.Text = LengthText.Summary(r);
        ItemsList.Items.Clear();
        foreach (var it in r.Items)
            ItemsList.Items.Add(LengthText.ItemLine(ItemsList.Items.Count, it));
        UsageText.Text = LengthText.Usage(r);
        OverText.Text = LengthText.Over(r);
        SetStatus(LengthText.StatusAfterCheck(r.State));
    }

    private LengthItemView? SelectedItem()
    {
        var s = (ItemsList.SelectedItem?.ToString() ?? "").Trim();
        var bar = s.IndexOf('｜');
        if (bar <= 0 || _report is null) return null;
        if (!int.TryParse(s.Substring(0, bar), out var idx)) return null;
        if (idx < 0 || idx >= _report.Items.Count) return null;
        return _report.Items[idx];
    }

    private void ShowDetail(LengthItemView it)
    {
        DetailText.Text = LengthText.Detail(it);
    }

    private void OnItemSelected(object sender, SelectionChangedEventArgs e)
    {
        var it = SelectedItem();
        if (it is not null) ShowDetail(it);
    }

    private void OnItemKeyDown(object sender, KeyRoutedEventArgs e)
    {
        // 键盘可达：Enter / Space 跳到所选检查项对应的槽位输入框。
        if (e.Key == Windows.System.VirtualKey.Enter || e.Key == Windows.System.VirtualKey.Space)
        {
            JumpToSelected();
            e.Handled = true;
        }
    }

    private void OnJumpToSlot(object sender, RoutedEventArgs e) => JumpToSelected();

    private void JumpToSelected()
    {
        var it = SelectedItem();
        if (it is null && _report is not null)
        {
            foreach (var o in _report.Items)
            {
                if (o.Status != "ok" && o.HasSlotId) { it = o; break; }
            }
        }
        if (it is null)
        {
            SetError("先在列表中选择一个检查项（或先检查出有问题的槽位），再跳到槽位。");
            return;
        }
        var sid = it.SlotId;
        if (sid.Length == 0 || !_slotBoxes.TryGetValue(sid, out var box))
        {
            SetError("所选项不是槽位级预算（kind=" + it.Kind + "，path=" + it.Path + "）；章节/全篇请按 path 定位到所属槽位后修改。");
            return;
        }
        box.Focus(FocusState.Programmatic);
        SetStatus("已跳到槽位 " + sid + "（path=" + it.Path + "，status=" + it.Status + "）；修改内容即时重算，不自动截断。");
    }

    private void OnPreflight(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_vm?.HasSpec != true) { SetError("先加载模板预算并输入槽位内容，再做长度预检。"); return; }
        RunCheck();
        if (_report is null) return;
        PreflightText.Text = LengthText.Preflight(_report);
        SetStatus(LengthText.PreflightStatus(_report));
    }

    private void OnSaveBudget(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_vm?.HasSpec != true) { SetError("先加载模板预算（只读），再编辑预算。"); return; }
        if (ConfirmCheck.IsChecked != true)
        {
            SetError("保存模板预算是写入：请先勾选「我确认本次写入（需确认）」。缺省不写入、零副作用。");
            return;
        }
        var slotId = (SlotIdBox.Text ?? "").Trim();
        var unit = ((UnitBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "chars").Trim();
        var call = _vm.SetSpecBudget(slotId, unit, ClearCheck.IsChecked == true, MinBox.Text ?? "", MaxBox.Text ?? "");
        if (call.Error.Length > 0) { SetError(call.Error); return; }
        if (call.Value is { } op && op.Ok)
        {
            ResultText.Text = LengthText.SavedTemplateBudget(op, slotId, unit);
            LoadSpecFromDisk();
            SetStatus("模板预算已保存并重新加载：预算变更会让旧检查 stale；请重新检查/预检。");
        }
        else SetError(Err(call.Response));
    }

    private void OnSavePreset(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_vm?.HasSpec != true) { SetError("先加载模板预算（只读），再保存预算。"); return; }
        if (ConfirmCheck.IsChecked != true)
        {
            SetError("保存预算到数据根是写入：请先勾选「我确认本次写入（需确认）」。缺省不写入。");
            return;
        }
        var call = _vm.SavePreset(true);
        if (call.Value is { } op && op.Ok)
        {
            ResultText.Text = LengthText.SavedPreset(op);
            SetStatus("规范化长度预算已落盘（length/budgets/<id>.json）；不修改任何槽位正文。");
        }
        else SetError(Err(call.Response));
    }
}
