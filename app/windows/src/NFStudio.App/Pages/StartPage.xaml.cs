using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Start;
using NFStudio.App.Core.Domain.Ui;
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
/// A-02：核心响应在这里交 StartViewParser 转 typed，页面只读 Domain/Start 的视图与 StartPageViewModel。
/// </summary>
public sealed partial class StartPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly StartPageViewModel _vm = new();

    public StartPage()
    {
        InitializeComponent();
    }

    private void ClearError()
    {
        ErrorText.Text = "";
        ErrorState.Hide();
        BlockerList.Items.Clear();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.Starts?.Root ?? "(未就绪)") +
            " · state 存 <root>/start-states/<id>.json；订单写 <root>/orders/；形态/模板/样例来自同一核心注册表（含已装域包）";
        RefreshOptions();
    }

    private void OnOpenOrders(object sender, RoutedEventArgs e)
    {
        Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current);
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
        if (_svc.Starts is null)
        {
            StatusText.Text = "按形态起步服务未就绪：" + (_svc.Error ?? "请稍后重试");
            ErrorState.Show(PageStates.StartServiceUnavailable(_svc.Error));
            return;
        }
        ClearError();
        FormList.Items.Clear();
        ChoicePanel.Visibility = Visibility.Collapsed;
        TemplateList.Items.Clear();
        SampleList.Items.Clear();
        HideTemplateEmpty();
        HideSampleEmpty();
        ResultText.Text = "";
        MissingText.Text = "";
        ChoiceText.Text = "";
        var res = _svc.Starts.Options();
        var view = StartViewParser.Options(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            ErrorState.Show(PageStates.StartLoadFailed(Err(res)));
            StatusText.Text = "读取形态选项失败（见错误与修复；首问仍是形态，不退回模板列表）";
            return;
        }
        _vm.ApplyOptions(view);
        DigestText.Text = "options_digest=" + StartText.Text(view.OptionsDigest) + " · registry_digest=" + StartText.Text(view.RegistryDigest) +
            " · templates_registry_digest=" + StartText.Short(view.TemplatesRegistryDigest) + " · samples_registry_digest=" + StartText.Short(view.SamplesRegistryDigest);
        var counts = view.Counts;
        foreach (var f in _vm.Options)
        {
            var src = f.Source;
            var pk = StartText.Text(src?.PackId);
            var srcText = StartText.Text(src?.Kind) + (pk.Length > 0 && pk != "builtin" ? ":" + pk : "");
            FormList.Items.Add(StartText.Text(f.FormId) + " · " + StartText.Text(f.Title) + " · v" + StartText.Text(f.Version) +
                " · templates=" + StartText.Long(f.TemplateCount) + " samples=" + StartText.Long(f.SampleCount) +
                " · [" + srcText + "] · form_digest=" + StartText.Short(f.FormDigest));
        }
        SetStep(1);
        StatusText.Text = "已读取 " + _vm.Options.Count + " 个交付形态（来自 registry；forms=" + StartText.Long(counts?.Forms) +
            " templates=" + StartText.Long(counts?.Templates) + " samples=" + StartText.Long(counts?.Samples) + "）。首问：这次要产出什么形态？";
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshOptions();

    private void OnFormSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        var i = FormList.SelectedIndex;
        if (i >= 0 && i < _vm.Options.Count)
        {
            var f = _vm.Options[i];
            StatusText.Text = "已选形态 " + StartText.Text(f.FormId) + "（v" + StartText.Text(f.Version) + "）；点「选这个形态 →」进入 2/3 查看模板/样例/空白。";
        }
    }

    private void OnTemplateSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        var i = TemplateList.SelectedIndex;
        if (i >= 0 && i < _vm.Templates.Count)
        {
            var t = _vm.Templates[i];
            StatusText.Text = "已选模板 " + StartText.Text(t.Id) + "；点「用所选模板起手」创建真实 draft 订单。";
        }
    }

    private void OnSampleSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        var i = SampleList.SelectedIndex;
        if (i >= 0 && i < _vm.Samples.Count)
        {
            var s = _vm.Samples[i];
            StatusText.Text = "已选样例 " + StartText.Text(s.Id) + "；点「用所选样例起手」打开真实订单并跑真实 order-can-build。";
        }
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
        if (_svc.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        if (!RequireConfirm()) return;
        var i = FormList.SelectedIndex;
        if (i < 0 || i >= _vm.Options.Count)
        {
            StatusText.Text = "请先在上面的形态列表选一个（首问=形态，选项来自 registry）。";
            return;
        }
        ClearError();
        var fid = StartText.Text(_vm.Options[i].FormId);
        var nr = _svc.Starts.StartNew(true);
        var nv = StartViewParser.New(nr);
        if (nv is null || nv.State is null)
        {
            ErrorText.Text = Err(nr);
            StatusText.Text = "新建按形态起步 state 失败（零写或未进入 2/3；见错误与修复）";
            return;
        }
        _vm.SetStateId(nv.State.Id);
        StateIdBox.Text = _vm.StateId;
        var cr = _svc.Starts.StartChoose(_vm.StateId, fid, true);
        var cv = StartViewParser.Transition(cr);
        if (cv is null)
        {
            ErrorText.Text = Err(cr);
            StatusText.Text = "已建 state 但选形态失败（可重试或恢复）：" + _vm.StateId;
            return;
        }
        ApplyState(cv);
        StatusText.Text = "已选形态 " + fid + " · step 2/3：从下面该形态的模板 / 完整样例 / 空白开单里选一个起点" + (StartText.StrictTrue(cv.Already) ? "（重复选择 already，state_digest 不变）" : "");
    }

    private void RenderChoices(StartChoicesView choices)
    {
        _vm.ApplyChoices(choices);
        TemplateList.Items.Clear();
        SampleList.Items.Clear();
        HideTemplateEmpty();
        HideSampleEmpty();
        ChoiceText.Text = "第二步 2/3 · 选起点：该形态有 templates=" + _vm.Templates.Count + " samples=" + _vm.Samples.Count + " options；blank 始终可用（只需标题）。";
        foreach (var t in _vm.Templates)
        {
            var fs = new List<string>();
            if (t.TargetFormats is not null) foreach (var x in t.TargetFormats) fs.Add(StartText.NodeText(x));
            TemplateList.Items.Add(StartText.Text(t.Id) + "@" + StartText.Text(t.Version) + " · " + StartText.Text(t.Title) +
                " · units=" + StartText.Long(t.UnitCount) + " · formats=" + string.Join(",", fs) + " · template_digest=" + StartText.Short(t.TemplateDigest));
        }
        if (_vm.Templates.Count == 0) ShowTemplateEmpty();
        foreach (var s in _vm.Samples)
        {
            var fs = new List<string>();
            if (s.ExportFormats is not null) foreach (var x in s.ExportFormats) fs.Add(StartText.NodeText(x));
            SampleList.Items.Add(StartText.Text(s.Id) + " · " + StartText.Text(s.Title) + " · order_id=" + StartText.Text(s.OrderId) +
                " · formats=" + string.Join(",", fs) + " · sample_digest=" + StartText.Short(s.SampleDigest));
        }
        if (_vm.Samples.Count == 0) ShowSampleEmpty();
        var lines = new List<string>();
        if (choices.Missing is not null)
            foreach (var m in choices.Missing)
                if (m is not null)
                    lines.Add("缺 " + StartText.Text(m.Kind) + " [" + StartText.Text(m.Code) + "] " + StartText.Text(m.Message) + " → " + StartText.Text(m.Fix));
        MissingText.Text = lines.Count == 0 ? "该形态模板/样例齐全（无 missing）。" : string.Join(" · ", lines);
    }

    private void ApplyState(StartTransitionView res)
    {
        var st = _vm.ApplyState(res);
        if (st is null)
        {
            StatusText.Text = "核心返回缺 state（见错误与修复）";
            return;
        }
        StateIdBox.Text = _vm.StateId;
        var cf = st.ChosenForm;
        if (cf is not null && st.Choices is not null)
        {
            RenderChoices(st.Choices);
            ChoicePanel.Visibility = Visibility.Visible;
        }
        else
        {
            ChoicePanel.Visibility = Visibility.Collapsed;
        }
        DigestText.Text = "state_digest=" + _vm.Digest + " · chosen_form.form_digest=" + StartText.Text(cf?.FormDigest) + " · start_kind=" + StartText.Text(st.StartKind);
        var status = StartText.Text(st.Status);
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
            StatusText.Text = "step 1/3：state " + _vm.StateId + " 等待选择交付形态。";
        }
    }

    private void ShowResult(StartStateView st)
    {
        var cb = st.CanBuild;
        var evaluated = StartText.StrictTrue(cb?.Evaluated);
        var passed = StartText.StrictTrue(cb?.Passed);
        var verdict = StartText.Text(cb?.Verdict);
        ResultText.Text = "3/3 结果 · 订单 " + StartText.Text(st.OrderId) + " · 路径 " + StartText.Text(st.OrderPath) +
            " · start_kind=" + StartText.Text(st.StartKind) + " · order_digest=" + StartText.Short(st.OrderDigest) +
            " · can_build: evaluated=" + (evaluated ? "true" : "false") + " verdict=" + verdict + " passed=" + (passed ? "true" : "false") +
            " · can_build_digest=" + StartText.Short(cb?.CanBuildDigest) + " · witness_present=" + (StartText.StrictTrue(cb?.WitnessPresent) ? "true" : "false");
        BlockerList.Items.Clear();
        if (cb?.Blockers is not null)
            foreach (var b in cb.Blockers)
                if (b is not null)
                    BlockerList.Items.Add("[" + StartText.Text(b.Code) + "] " + StartText.Text(b.Path) + " " + StartText.Text(b.Message) + " → fix: " + StartText.Text(b.Fix));
        ErrorText.Text = "";
        if (!evaluated)
            StatusText.Text = "已创建真实 draft 订单（delivery_form 已归档）：can_build 未评估（缺 plan/inventory），不宣称可装配；见 blockers 与 fix。";
        else if (passed)
            StatusText.Text = "已创建生产单，预检通过：可以开始装配；重复同一请求会复用同一张单。";
        else
            StatusText.Text = "已创建真实订单，但 can-build verdict=" + verdict + "（passed=false）：按 blockers 修复，不宣称可装配。";
    }

    private void OnTemplateStart(object sender, RoutedEventArgs e)
    {
        if (_svc.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        if (!RequireConfirm()) return;
        var i = TemplateList.SelectedIndex;
        if (i < 0 || i >= _vm.Templates.Count)
        {
            StatusText.Text = "请先选择一个模板（或在 1/3 返回重选形态；缺模板时用空白开单）。";
            return;
        }
        ClearError();
        var res = _svc.Starts.StartStart(_vm.StateId, "template", true, templateId: StartText.Text(_vm.Templates[i].Id));
        var view = StartViewParser.Transition(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "模板起手失败（见错误与修复；未创建订单/state 未改）";
            return;
        }
        ApplyState(view);
    }

    private void OnSampleStart(object sender, RoutedEventArgs e)
    {
        if (_svc.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        if (!RequireConfirm()) return;
        var i = SampleList.SelectedIndex;
        if (i < 0 || i >= _vm.Samples.Count)
        {
            StatusText.Text = "请先选择一个完整样例（缺样例时用模板或空白开单）。";
            return;
        }
        ClearError();
        var res = _svc.Starts.StartStart(_vm.StateId, "sample", true, sampleId: StartText.Text(_vm.Samples[i].Id));
        var view = StartViewParser.Transition(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "样例起手失败（见错误与修复；不创建/不覆盖不匹配订单）";
            return;
        }
        ApplyState(view);
    }

    private void OnBlankStart(object sender, RoutedEventArgs e)
    {
        if (_svc.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        if (!RequireConfirm()) return;
        var title = (BlankTitleBox.Text ?? "").Trim();
        if (title.Length == 0)
        {
            StatusText.Text = "空白开单需先填标题（不静默默认标题）：请在「空白开单标题」输入框填写。";
            return;
        }
        ClearError();
        var res = _svc.Starts.StartStart(_vm.StateId, "blank", true, title: title);
        var view = StartViewParser.Transition(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "空白开单失败（见错误与修复；未写订单）";
            return;
        }
        ApplyState(view);
    }

    private void OnRechoose(object sender, RoutedEventArgs e)
    {
        if (_svc.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        if (!RequireConfirm()) return;
        ClearError();
        var res = _svc.Starts.StartBack(_vm.StateId, true);
        var view = StartViewParser.Transition(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "返回重选被拒绝（已创建订单不可静默改/换形态；可新建 state 或打开订单列表）";
            return;
        }
        ApplyState(view);
        StatusText.Text = "已回到 1/3（原选择 replaced 已记入 history，可重选形态；未创建前不丢原记录）";
    }

    private void OnResume(object sender, RoutedEventArgs e)
    {
        if (_svc.Starts is null) { StatusText.Text = "服务未就绪"; return; }
        var sid = (StateIdBox.Text ?? "").Trim();
        if (sid.Length == 0)
        {
            StatusText.Text = "恢复需要 state id（start_...）：从上次结果或 StateIdBox 取，或先 new 一个。";
            return;
        }
        ClearError();
        var res = _svc.Starts.StartShow(sid);
        var view = StartViewParser.Transition(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "恢复失败（state 不存在/坏/摘要不符时零写，不静默信任）";
            return;
        }
        ApplyState(view);
        StatusText.Text = "已恢复 state " + sid + " 到当前步骤（只读 show，不写盘；next 指引见 CLI 输出）";
    }
}
