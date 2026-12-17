using System;
using System.Collections.Generic;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-36 按形态起步 Studio 页（静态面）：经 StartService 调同一 core op
/// start-options/new/choose/back/start/show（resume 与 show 同一只读 op）。
/// 首屏只列交付形态（来自 V6-29 registry，含已装域包自定义 forms），选后展示该形态模板/完整样例/空白单与显式 missing。
/// 三步进度 1/3 → 2/3 → 3/3；可返回重选（记录 replaced）与按 state id 恢复；已创建重复提交显示 already 同订单；
/// 错误码/message/path/fix 文字化；键盘 Tab/Enter/AccessKey，读屏 AutomationProperties.Name + LiveSetting。
/// 本机 WinUI 构建 / UI smoke / 读屏实测未跑，方案 §10 如实登记。
/// </summary>
public sealed partial class StartPage : Page
{
    private JsonArray _options = new();
    private JsonArray _templates = new();
    private JsonArray _samples = new();
    private string _stateId = "";
    private string _formId = "";
    private string _digest = "";

    public StartPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static bool B(JsonNode? n) =>
        n is JsonValue v && v.TryGetValue<bool>(out var b) && b;

    private static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") + " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根");

    private void ClearError()
    {
        ErrorText.Text = "";
        BlockerList.Items.Clear();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Starts?.Root ?? "(未就绪)") +
            " · state 存 <root>/start-states/<id>.json；订单写 <root>/orders/；形态/模板/样例来自同一核心注册表（含已装域包）";
        RefreshOptions();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnOpenOrders(object sender, RoutedEventArgs e)
    {
        Frame.Navigate(typeof(OrdersPage));
    }

    private void SetStep(int step)
    {
        if (step == 1) StepText.Text = "步骤 1/3 · 这次要产出什么形态？（选项来自 V6-29 registry，含域包自定义 forms）";
        else if (step == 2) StepText.Text = "步骤 2/3 · 选起点：模板 / 完整样例 / 空白开单（该形态当前可用项如下；可返回 1/3 重选）";
        else StepText.Text = "步骤 3/3 · 创建/打开真实 nf-production-order（显示 can_build 结论与证据）";
    }

    private bool RequireConfirm()
    {
        if (ConfirmCheck.IsChecked == true) return true;
        StatusText.Text = "需勾选确认：写操作未发送（零写）。请先勾选「我确认写入」。";
        return false;
    }

    private void RefreshOptions()
    {
        if (AppServices.Starts is null)
        {
            StatusText.Text = "按形态起步服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        ClearError();
        FormList.Items.Clear();
        ChoicePanel.Visibility = Visibility.Collapsed;
        TemplateList.Items.Clear();
        SampleList.Items.Clear();
        ResultText.Text = "";
        MissingText.Text = "";
        ChoiceText.Text = "";
        var res = AppServices.Starts.Options();
        if (res.Result is not JsonObject o || o["options"] is not JsonArray opts)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取形态选项失败（见错误与修复；首问仍是形态，不退回模板列表）";
            return;
        }
        _options = opts;
        DigestText.Text = "options_digest=" + S(o["options_digest"]) + " · registry_digest=" + S(o["registry_digest"]) +
            " · templates_registry_digest=" + Short(S(o["templates_registry_digest"])) + " · samples_registry_digest=" + Short(S(o["samples_registry_digest"]));
        var counts = o["counts"] as JsonObject;
        foreach (var n in _options)
        {
            if (n is not JsonObject f) continue;
            var src = f["source"] as JsonObject;
            var srcText = S(src?["kind"]) + (S(src?["pack_id"]) is string pk && pk.Length > 0 && pk != "builtin" ? ":" + pk : "");
            FormList.Items.Add(S(f["form_id"]) + " · " + S(f["title"]) + " · v" + S(f["version"]) +
                " · templates=" + S(f["template_count"]) + " samples=" + S(f["sample_count"]) +
                " · [" + srcText + "] · form_digest=" + Short(S(f["form_digest"])));
        }
        SetStep(1);
        StatusText.Text = "已读取 " + _options.Count + " 个交付形态（来自 registry；forms=" + S(counts?["forms"]) +
            " templates=" + S(counts?["templates"]) + " samples=" + S(counts?["samples"]) + "）。首问：这次要产出什么形态？";
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshOptions();

    private void OnFormSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        var i = FormList.SelectedIndex;
        if (i >= 0 && i < _options.Count && _options[i] is JsonObject f)
            StatusText.Text = "已选形态 " + S(f["form_id"]) + "（v" + S(f["version"]) + "）；点「选这个形态 →」进入 2/3 查看模板/样例/空白。";
    }

    private void OnTemplateSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        var i = TemplateList.SelectedIndex;
        if (i >= 0 && i < _templates.Count && _templates[i] is JsonObject t)
            StatusText.Text = "已选模板 " + S(t["id"]) + "；点「用所选模板起手」创建真实 draft 订单。";
    }

    private void OnSampleSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        var i = SampleList.SelectedIndex;
        if (i >= 0 && i < _samples.Count && _samples[i] is JsonObject s)
            StatusText.Text = "已选样例 " + S(s["id"]) + "；点「用所选样例起手」打开真实订单并跑真实 order-can-build。";
    }

    private void OnListKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Enter) return;
        e.Handled = true;
        if (ReferenceEquals(sender, FormList)) OnChoose(FormList, new RoutedEventArgs());
        else if (ReferenceEquals(sender, TemplateList)) OnTemplateStart(TemplateList, new RoutedEventArgs());
        else if (ReferenceEquals(sender, SampleList)) OnSampleStart(SampleList, new RoutedEventArgs());
    }

    private void OnChoose(object sender, RoutedEventArgs e)
    {
        if (AppServices.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        if (!RequireConfirm()) return;
        var i = FormList.SelectedIndex;
        if (i < 0 || i >= _options.Count || _options[i] is not JsonObject f)
        {
            StatusText.Text = "请先在上面的形态列表选一个（首问=形态，选项来自 registry）。";
            return;
        }
        ClearError();
        var fid = S(f["form_id"]);
        var nr = AppServices.Starts.StartNew(true);
        if (nr.Result is not JsonObject nres || nres["state"] is not JsonObject nst)
        {
            ErrorText.Text = Err(nr);
            StatusText.Text = "新建按形态起步 state 失败（零写或未进入 2/3；见错误与修复）";
            return;
        }
        _stateId = S(nst["id"]);
        StateIdBox.Text = _stateId;
        var cr = AppServices.Starts.StartChoose(_stateId, fid, true);
        if (cr.Result is not JsonObject cres)
        {
            ErrorText.Text = Err(cr);
            StatusText.Text = "已建 state 但选形态失败（可重试或恢复）：" + _stateId;
            return;
        }
        ApplyState(cres);
        StatusText.Text = "已选形态 " + fid + " · step 2/3：从下面该形态的模板 / 完整样例 / 空白开单里选一个起点" + (B(cres["already"]) ? "（重复选择 already，state_digest 不变）" : "");
    }

    private void RenderChoices(JsonObject choices)
    {
        _templates = choices["templates"] as JsonArray ?? new JsonArray();
        _samples = choices["samples"] as JsonArray ?? new JsonArray();
        TemplateList.Items.Clear();
        SampleList.Items.Clear();
        ChoiceText.Text = "第二步 2/3 · 选起点：该形态有 templates=" + _templates.Count + " samples=" + _samples.Count + " options；blank 始终可用（只需标题）。";
        foreach (var tn in _templates)
        {
            if (tn is not JsonObject t) continue;
            var fmts = t["target_formats"] as JsonArray;
            var fs = new List<string>();
            if (fmts is not null) foreach (var x in fmts) fs.Add(S(x));
            TemplateList.Items.Add(S(t["id"]) + "@" + S(t["version"]) + " · " + S(t["title"]) +
                " · units=" + S(t["unit_count"]) + " · formats=" + string.Join(",", fs) + " · template_digest=" + Short(S(t["template_digest"])));
        }
        if (_templates.Count == 0) TemplateList.Items.Add("（显式缺模板：该形态没有已注册模板；仍可用空白开单）");
        foreach (var sn in _samples)
        {
            if (sn is not JsonObject s) continue;
            var fmts = s["export_formats"] as JsonArray;
            var fs = new List<string>();
            if (fmts is not null) foreach (var x in fmts) fs.Add(S(x));
            SampleList.Items.Add(S(s["id"]) + " · " + S(s["title"]) + " · order_id=" + S(s["order_id"]) +
                " · formats=" + string.Join(",", fs) + " · sample_digest=" + Short(S(s["sample_digest"])));
        }
        if (_samples.Count == 0) SampleList.Items.Add("（显式缺样例：该形态没有已注册完整样例；可模板起手或空白开单）");
        var missing = choices["missing"] as JsonArray;
        var lines = new List<string>();
        if (missing is not null)
            foreach (var mn in missing)
                if (mn is JsonObject m)
                    lines.Add("缺 " + S(m["kind"]) + " [" + S(m["code"]) + "] " + S(m["message"]) + " → " + S(m["fix"]));
        MissingText.Text = lines.Count == 0 ? "该形态模板/样例齐全（无 missing）。" : string.Join(" · ", lines);
    }

    private void ApplyState(JsonObject res)
    {
        if (res["state"] is not JsonObject st)
        {
            StatusText.Text = "核心返回缺 state（见错误与修复）";
            return;
        }
        _stateId = S(st["id"]);
        StateIdBox.Text = _stateId;
        _digest = S(res["state_digest"]);
        var cf = st["chosen_form"] as JsonObject;
        if (cf is not null) _formId = S(cf["form_id"]);
        var choices = st["choices"] as JsonObject;
        if (cf is not null && choices is not null)
        {
            RenderChoices(choices);
            ChoicePanel.Visibility = Visibility.Visible;
        }
        else
        {
            ChoicePanel.Visibility = Visibility.Collapsed;
        }
        DigestText.Text = "state_digest=" + _digest + " · chosen_form.form_digest=" + S(cf?["form_digest"]) + " · start_kind=" + S(st["start_kind"]);
        var status = S(st["status"]);
        if (status == "created")
        {
            SetStep(3);
            ShowResult(st);
        }
        else if (cf is not null)
        {
            SetStep(2);
        }
        else
        {
            SetStep(1);
            ClearError();
            StatusText.Text = "step 1/3：state " + _stateId + " 等待选择交付形态。";
        }
    }

    private void ShowResult(JsonObject st)
    {
        var cb = st["can_build"] as JsonObject;
        var evaluated = B(cb?["evaluated"]);
        var passed = B(cb?["passed"]);
        var verdict = S(cb?["verdict"]);
        ResultText.Text = "3/3 结果 · 订单 " + S(st["order_id"]) + " · 路径 " + S(st["order_path"]) +
            " · start_kind=" + S(st["start_kind"]) + " · order_digest=" + Short(S(st["order_digest"])) +
            " · can_build: evaluated=" + (evaluated ? "true" : "false") + " verdict=" + verdict + " passed=" + (passed ? "true" : "false") +
            " · can_build_digest=" + Short(S(cb?["can_build_digest"])) + " · witness_present=" + (B(cb?["witness_present"]) ? "true" : "false");
        BlockerList.Items.Clear();
        var blockers = cb?["blockers"] as JsonArray;
        if (blockers is not null)
            foreach (var bn in blockers)
                if (bn is JsonObject b)
                    BlockerList.Items.Add("[" + S(b["code"]) + "] " + S(b["path"]) + " " + S(b["message"]) + " → fix: " + S(b["fix"]));
        ErrorText.Text = "";
        if (!evaluated)
            StatusText.Text = "已创建真实 draft 订单（delivery_form 已归档）：can_build 未评估（缺 plan/inventory），不宣称可装配；见 blockers 与 fix。";
        else if (passed)
            StatusText.Text = "已创建真实订单且真实 can-build verdict=can_build：可装配（witness 与 can_build_digest 见上）；重复同一请求返回 already 同 order_id。";
        else
            StatusText.Text = "已创建真实订单，但 can-build verdict=" + verdict + "（passed=false）：按 blockers 修复，不宣称可装配。";
    }

    private void OnTemplateStart(object sender, RoutedEventArgs e)
    {
        if (AppServices.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        if (!RequireConfirm()) return;
        var i = TemplateList.SelectedIndex;
        if (i < 0 || i >= _templates.Count || _templates[i] is not JsonObject t)
        {
            StatusText.Text = "请先选择一个模板（或在 1/3 返回重选形态；缺模板时用空白开单）。";
            return;
        }
        ClearError();
        var res = AppServices.Starts.StartStart(_stateId, "template", true, templateId: S(t["id"]));
        if (res.Result is not JsonObject o)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "模板起手失败（见错误与修复；未创建订单/state 未改）";
            return;
        }
        ApplyState(o);
    }

    private void OnSampleStart(object sender, RoutedEventArgs e)
    {
        if (AppServices.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        if (!RequireConfirm()) return;
        var i = SampleList.SelectedIndex;
        if (i < 0 || i >= _samples.Count || _samples[i] is not JsonObject s)
        {
            StatusText.Text = "请先选择一个完整样例（缺样例时用模板或空白开单）。";
            return;
        }
        ClearError();
        var res = AppServices.Starts.StartStart(_stateId, "sample", true, sampleId: S(s["id"]));
        if (res.Result is not JsonObject o)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "样例起手失败（见错误与修复；不创建/不覆盖不匹配订单）";
            return;
        }
        ApplyState(o);
    }

    private void OnBlankStart(object sender, RoutedEventArgs e)
    {
        if (AppServices.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        if (!RequireConfirm()) return;
        var title = (BlankTitleBox.Text ?? "").Trim();
        if (title.Length == 0)
        {
            StatusText.Text = "空白开单需先填标题（不静默默认标题）：请在「空白开单标题」输入框填写。";
            return;
        }
        ClearError();
        var res = AppServices.Starts.StartStart(_stateId, "blank", true, title: title);
        if (res.Result is not JsonObject o)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "空白开单失败（见错误与修复；未写订单）";
            return;
        }
        ApplyState(o);
    }

    private void OnRechoose(object sender, RoutedEventArgs e)
    {
        if (AppServices.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        if (!RequireConfirm()) return;
        ClearError();
        var res = AppServices.Starts.StartBack(_stateId, true);
        if (res.Result is not JsonObject o)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "返回重选被拒绝（已创建订单不可静默改/换形态；可新建 state 或打开订单列表）";
            return;
        }
        ApplyState(o);
        StatusText.Text = "已回到 1/3（原选择 replaced 已记入 history，可重选形态；未创建前不丢原记录）";
    }

    private void OnResume(object sender, RoutedEventArgs e)
    {
        if (AppServices.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        var sid = (StateIdBox.Text ?? "").Trim();
        if (sid.Length == 0)
        {
            StatusText.Text = "恢复需要 state id（start_...）：从上次结果或 StateIdBox 取，或先 new 一个。";
            return;
        }
        ClearError();
        var res = AppServices.Starts.StartShow(sid);
        if (res.Result is not JsonObject o)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "恢复失败（state 不存在/坏/摘要不符时零写，不静默信任）";
            return;
        }
        ApplyState(o);
        StatusText.Text = "已恢复 state " + sid + " 到当前步骤（只读 show，不写盘；next 指引见 CLI 输出）";
    }
}
