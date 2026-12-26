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
        RootText.Text = UxText.Format("UxCode_Start_RootTextFormat", _svc.Starts?.Root ?? UxText.Get("UxCode_Start_NotReadyParen"));
        RefreshOptions();
    }

    private void OnOpenOrders(object sender, RoutedEventArgs e)
    {
        Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current);
    }

    private void SetStep(int step)
    {
        if (step == 1) StepText.Text = UxText.Get("UxCode_Start_Step1Text");
        else if (step == 2) StepText.Text = UxText.Get("UxCode_Start_Step2Text");
        else StepText.Text = UxText.Get("UxCode_Start_Step3Text");
    }

    private bool RequireConfirm()
    {
        if (ConfirmCheck.IsChecked == true) return true;
        StatusText.Text = UxText.Get("UxCode_Start_ConfirmRequired");
        return false;
    }

    private void RefreshOptions()
    {
        if (_svc.Starts is null)
        {
            StatusText.Text = UxText.Get("UxCode_Start_ServiceNotReadyPrefix") + (_svc.Error ?? UxText.Get("UxCode_Start_TryAgainLater"));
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
            StatusText.Text = UxText.Get("UxCode_Start_OptionsLoadFailedStatus");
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
        StatusText.Text = UxText.Format("UxCode_Start_OptionsLoadedFormat", _vm.Options.Count, StartText.Long(counts?.Forms),
            StartText.Long(counts?.Templates), StartText.Long(counts?.Samples));
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshOptions();

    private void OnFormSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        var i = FormList.SelectedIndex;
        if (i >= 0 && i < _vm.Options.Count)
        {
            var f = _vm.Options[i];
            StatusText.Text = UxText.Format("UxCode_Start_FormSelectedStatusFormat", StartText.Text(f.FormId), StartText.Text(f.Version));
        }
    }

    private void OnTemplateSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        var i = TemplateList.SelectedIndex;
        if (i >= 0 && i < _vm.Templates.Count)
        {
            var t = _vm.Templates[i];
            StatusText.Text = UxText.Format("UxCode_Start_TemplateSelectedStatusFormat", StartText.Text(t.Id));
        }
    }

    private void OnSampleSelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        var i = SampleList.SelectedIndex;
        if (i >= 0 && i < _vm.Samples.Count)
        {
            var s = _vm.Samples[i];
            StatusText.Text = UxText.Format("UxCode_Start_SampleSelectedStatusFormat", StartText.Text(s.Id));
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
        if (_svc.Starts is null) { StatusText.Text = UxText.Get("UxCode_Start_ServiceUnavailableShort"); return; }
        if (!RequireConfirm()) return;
        var i = FormList.SelectedIndex;
        if (i < 0 || i >= _vm.Options.Count)
        {
            StatusText.Text = UxText.Get("UxCode_Start_SelectFormFirst");
            return;
        }
        ClearError();
        var fid = StartText.Text(_vm.Options[i].FormId);
        var nr = _svc.Starts.StartNew(true);
        var nv = StartViewParser.New(nr);
        if (nv is null || nv.State is null)
        {
            ErrorText.Text = Err(nr);
            StatusText.Text = UxText.Get("UxCode_Start_NewStateFailed");
            return;
        }
        _vm.SetStateId(nv.State.Id);
        StateIdBox.Text = _vm.StateId;
        var cr = _svc.Starts.StartChoose(_vm.StateId, fid, true);
        var cv = StartViewParser.Transition(cr);
        if (cv is null)
        {
            ErrorText.Text = Err(cr);
            StatusText.Text = UxText.Get("UxCode_Start_ChooseFormFailedPrefix") + _vm.StateId;
            return;
        }
        ApplyState(cv);
        StatusText.Text = UxText.Format("UxCode_Start_FormChosenStep2Format", fid) + (StartText.StrictTrue(cv.Already) ? UxText.Get("UxCode_Start_AlreadyUnchangedSuffix") : "");
    }

    private void RenderChoices(StartChoicesView choices)
    {
        _vm.ApplyChoices(choices);
        TemplateList.Items.Clear();
        SampleList.Items.Clear();
        HideTemplateEmpty();
        HideSampleEmpty();
        ChoiceText.Text = UxText.Format("UxCode_Start_ChoiceStep2Format", _vm.Templates.Count, _vm.Samples.Count);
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
                    lines.Add(UxText.Format("UxCode_Start_MissingLineFormat", StartText.Text(m.Kind), StartText.Text(m.Code), StartText.Text(m.Message), StartText.Text(m.Fix)));
        MissingText.Text = lines.Count == 0 ? UxText.Get("UxCode_Start_MissingNone") : string.Join(" · ", lines);
    }

    private void ApplyState(StartTransitionView res)
    {
        var st = _vm.ApplyState(res);
        if (st is null)
        {
            StatusText.Text = UxText.Get("UxCode_Start_CoreStateMissing");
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
            StatusText.Text = UxText.Format("UxCode_Start_WaitingFormStatusFormat", _vm.StateId);
        }
    }

    private void ShowResult(StartStateView st)
    {
        var cb = st.CanBuild;
        var evaluated = StartText.StrictTrue(cb?.Evaluated);
        var passed = StartText.StrictTrue(cb?.Passed);
        var verdict = StartText.Text(cb?.Verdict);
        ResultText.Text = UxText.Get("UxCode_Start_ResultOrderPrefix") + StartText.Text(st.OrderId) + UxText.Get("UxCode_Start_ResultPathPrefix") + StartText.Text(st.OrderPath) +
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
            StatusText.Text = UxText.Get("UxCode_Start_CreatedDraftUnchecked");
        else if (passed)
            StatusText.Text = UxText.Get("UxCode_Start_CreatedPreflightPassed");
        else
            StatusText.Text = UxText.Format("UxCode_Start_CreatedVerdictFormat", verdict);
    }

    private void OnTemplateStart(object sender, RoutedEventArgs e)
    {
        if (_svc.Starts is null) { StatusText.Text = UxText.Get("UxCode_Start_ServiceUnavailableShort"); return; }
        if (!RequireConfirm()) return;
        var i = TemplateList.SelectedIndex;
        if (i < 0 || i >= _vm.Templates.Count)
        {
            StatusText.Text = UxText.Get("UxCode_Start_SelectTemplateFirst");
            return;
        }
        ClearError();
        var res = _svc.Starts.StartStart(_vm.StateId, "template", true, templateId: StartText.Text(_vm.Templates[i].Id));
        var view = StartViewParser.Transition(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_Start_TemplateStartFailed");
            return;
        }
        ApplyState(view);
    }

    private void OnSampleStart(object sender, RoutedEventArgs e)
    {
        if (_svc.Starts is null) { StatusText.Text = UxText.Get("UxCode_Start_ServiceUnavailableShort"); return; }
        if (!RequireConfirm()) return;
        var i = SampleList.SelectedIndex;
        if (i < 0 || i >= _vm.Samples.Count)
        {
            StatusText.Text = UxText.Get("UxCode_Start_SelectSampleFirst");
            return;
        }
        ClearError();
        var res = _svc.Starts.StartStart(_vm.StateId, "sample", true, sampleId: StartText.Text(_vm.Samples[i].Id));
        var view = StartViewParser.Transition(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_Start_SampleStartFailed");
            return;
        }
        ApplyState(view);
    }

    private void OnBlankStart(object sender, RoutedEventArgs e)
    {
        if (_svc.Starts is null) { StatusText.Text = UxText.Get("UxCode_Start_ServiceUnavailableShort"); return; }
        if (!RequireConfirm()) return;
        var title = (BlankTitleBox.Text ?? "").Trim();
        if (title.Length == 0)
        {
            StatusText.Text = UxText.Get("UxCode_Start_BlankNeedsTitle");
            return;
        }
        ClearError();
        var res = _svc.Starts.StartStart(_vm.StateId, "blank", true, title: title);
        var view = StartViewParser.Transition(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_Start_BlankStartFailed");
            return;
        }
        ApplyState(view);
    }

    private void OnRechoose(object sender, RoutedEventArgs e)
    {
        if (_svc.Starts is null) { StatusText.Text = UxText.Get("UxCode_Start_ServiceUnavailableShort"); return; }
        if (!RequireConfirm()) return;
        ClearError();
        var res = _svc.Starts.StartBack(_vm.StateId, true);
        var view = StartViewParser.Transition(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_Start_RechooseRejected");
            return;
        }
        ApplyState(view);
        StatusText.Text = UxText.Get("UxCode_Start_RechooseDone");
    }

    private void OnResume(object sender, RoutedEventArgs e)
    {
        if (_svc.Starts is null) { StatusText.Text = UxText.Get("UxCode_Start_ServiceUnavailableShort"); return; }
        var sid = (StateIdBox.Text ?? "").Trim();
        if (sid.Length == 0)
        {
            StatusText.Text = UxText.Get("UxCode_Start_ResumeNeedsStateId");
            return;
        }
        ClearError();
        var res = _svc.Starts.StartShow(sid);
        var view = StartViewParser.Transition(res);
        if (view is null)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_Start_ResumeFailed");
            return;
        }
        ApplyState(view);
        StatusText.Text = UxText.Format("UxCode_Start_ResumedFormat", sid);
    }
}
