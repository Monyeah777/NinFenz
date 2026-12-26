using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.FormTemplates;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-34 形态模板与样例库 Studio 页（静态面）：经 FormTemplateService 调同一 core op
/// form-template-list/show/start、form-sample-list/show/verify/open/export。
/// 以形态为 key 的模板卡片 + 完整样例卡片（内嵌真实订单/文档/build/expected），
/// 「以此形态开一单」→ form-template-start（需勾选确认；模板只读不改；显示新订单 id/path 并可跳订单列表）；
/// 样例可打开（写 store，不覆盖不同旧单）/ 验证（真实 can-build + 临时 export 比对 sha）/ 导出（写文件+manifest，需确认）。
/// 键盘：列表回车加载详情；按钮 AccessKey；读屏：AutomationProperties.Name + LiveSetting；状态文字化不只颜色。
/// A-02：读/展示/操作路径全部经 Domain/FormTemplates 的 typed view model；页面不碰 JSON 节点。
/// 本机 WinUI 构建/UI smoke 未实跑，方案 §10 如实登记。
/// </summary>
public sealed partial class FormTemplatePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private FormTemplatePageViewModel? _vm;
    private bool _loading;
    private IReadOnlyList<FormTemplateCardView> _templates = Array.Empty<FormTemplateCardView>();
    private IReadOnlyList<FormSampleCardView> _samples = Array.Empty<FormSampleCardView>();
    private int _templateCount;
    private int _sampleCount;

    public FormTemplatePage()
    {
        InitializeComponent();
    }

    private FormTemplatePageViewModel? Vm
    {
        get
        {
            if (_vm is null)
            {
                var service = _svc.FormTemplates;
                if (service is not null) _vm = new FormTemplatePageViewModel(service);
            }
            return _vm;
        }
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        IssueList.Items.Clear();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        _vm = null;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Get("UxCode_FormTemplate_RootTextPrefix") + (_svc.FormTemplates?.Root ?? UxText.Get("UxCode_FormTemplate_NotReady")) +
            UxText.Get("UxCode_FormTemplate_RootSourceSuffix");
        RefreshAll();
    }

    private void RefreshAll()
    {
        if (_svc.FormTemplates is null || Vm is not { } vm)
        {
            StatusText.Text = UxText.Format("UxCode_FormTemplate_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_FormTemplate_TryAgainLater"));
            return;
        }
        _loading = true;
        ClearErrors();
        TemplateList.Items.Clear();
        SampleList.Items.Clear();
        TemplateDetailText.Text = "";
        SampleDetailText.Text = "";
        DigestText.Text = "";
        MissingText.Text = "";
        _templates = Array.Empty<FormTemplateCardView>();
        _samples = Array.Empty<FormSampleCardView>();
        _templateCount = 0;
        _sampleCount = 0;
        var tres = vm.TemplateList();
        if (tres.Value is not { } treg)
        {
            ErrorText.Text = Err(tres.Response);
            StatusText.Text = UxText.Get("UxCode_FormTemplate_ReadTemplateRegistryFailed");
            _loading = false;
            return;
        }
        _templates = treg.Templates;
        _templateCount = treg.TemplateCount;
        var missingLines = new List<string>();
        foreach (var t in _templates) TemplateList.Items.Add(FormTemplateText.TemplateLine(t));
        foreach (var c in treg.Conflicts) TemplateList.Items.Add(FormTemplateText.ConflictLine(c));
        foreach (var iv in treg.Invalid) TemplateList.Items.Add(FormTemplateText.InvalidLine(iv));
        foreach (var m in treg.FormsWithoutTemplate) missingLines.Add(FormTemplateText.MissingTemplateLine(m));
        var sres = vm.SampleList();
        if (sres.Value is not { } sreg)
        {
            ErrorText.Text = Err(sres.Response);
            StatusText.Text = UxText.Get("UxCode_FormTemplate_ReadSampleRegistryFailed");
            MissingText.Text = string.Join(" · ", missingLines);
            _loading = false;
            return;
        }
        _samples = sreg.Samples;
        _sampleCount = sreg.SampleCount;
        foreach (var s in _samples) SampleList.Items.Add(FormTemplateText.SampleLine(s));
        foreach (var c in sreg.Conflicts) SampleList.Items.Add(FormTemplateText.ConflictLine(c));
        foreach (var iv in sreg.Invalid) SampleList.Items.Add(FormTemplateText.InvalidLine(iv));
        foreach (var m in sreg.FormsWithoutSample) missingLines.Add(FormTemplateText.MissingSampleForFormLine(m));
        foreach (var m in sreg.TemplatesWithoutSample) missingLines.Add(FormTemplateText.MissingSampleForTemplateLine(m));
        MissingText.Text = string.Join(" · ", missingLines);
        DigestText.Text = FormTemplateText.RegistryDigestLine(treg, sreg);
        StatusText.Text = FormTemplateText.LoadedStatus(_templateCount, _sampleCount);
        _loading = false;
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshAll();

    private string SelectedTemplateId()
    {
        var idx = TemplateList.SelectedIndex;
        if (idx < 0 || idx >= _templates.Count) return "";
        return _templates[idx].Id;
    }

    private string SelectedSampleId()
    {
        var idx = SampleList.SelectedIndex;
        if (idx < 0 || idx >= _samples.Count) return "";
        return _samples[idx].Id;
    }

    private void OnTemplateKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { OnShowTemplate(sender, e); e.Handled = true; }
    }

    private void OnSampleKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { OnShowSample(sender, e); e.Handled = true; }
    }

    private void OnTemplateSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_loading) return;
        var idx = TemplateList.SelectedIndex;
        if (idx < 0 || idx >= _templates.Count) return;
        ShowTemplateFor(idx);
    }

    private void OnSampleSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_loading) return;
        var idx = SampleList.SelectedIndex;
        if (idx < 0 || idx >= _samples.Count) return;
        ShowSampleFor(idx);
    }

    private void OnShowTemplate(object sender, RoutedEventArgs e)
    {
        var idx = TemplateList.SelectedIndex;
        if (idx < 0 || idx >= _templates.Count) { StatusText.Text = UxText.Get("UxCode_FormTemplate_SelectTemplateFirst"); return; }
        ShowTemplateFor(idx);
    }

    private void ShowTemplateFor(int idx)
    {
        if (_svc.FormTemplates is null || Vm is not { } vm) return;
        if (idx < 0 || idx >= _templates.Count) return;
        var id = _templates[idx].Id;
        if (id.Length == 0) return;
        ClearErrors();
        var res = vm.TemplateShow(id);
        if (res.Value is not { } view)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = UxText.Get("UxCode_FormTemplate_ReadTemplateDetailFailed");
            return;
        }
        TemplateDetailText.Text = FormTemplateText.TemplateDetail(view);
        StatusText.Text = UxText.Format("UxCode_FormTemplate_TemplateDetailLoadedFormat", id);
        DigestText.Text = FormTemplateText.TemplateDetailDigest(view);
    }

    private void ShowSampleFor(int idx)
    {
        if (_svc.FormTemplates is null || Vm is not { } vm) return;
        if (idx < 0 || idx >= _samples.Count) return;
        var id = _samples[idx].Id;
        if (id.Length == 0) return;
        ClearErrors();
        var res = vm.SampleShow(id);
        if (res.Value is not { } view)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = UxText.Get("UxCode_FormTemplate_ReadSampleDetailFailed");
            return;
        }
        SampleDetailText.Text = FormTemplateText.SampleDetail(view);
        StatusText.Text = UxText.Format("UxCode_FormTemplate_SampleDetailLoadedFormat", id);
        DigestText.Text = FormTemplateText.SampleDetailDigest(view);
    }

    private void OnShowSample(object sender, RoutedEventArgs e)
    {
        var idx = SampleList.SelectedIndex;
        if (idx < 0 || idx >= _samples.Count) { StatusText.Text = UxText.Get("UxCode_FormTemplate_SelectSampleFirst"); return; }
        ShowSampleFor(idx);
    }

    private bool RequireConfirm(string what)
    {
        if (ConfirmCheck.IsChecked == true) return true;
        StatusText.Text = UxText.Format("UxCode_FormTemplate_ConfirmRequiredFormat", what);
        return false;
    }

    private void OnStartFromTemplate(object sender, RoutedEventArgs e)
    {
        if (_svc.FormTemplates is null || Vm is not { } vm) { StatusText.Text = UxText.Get("UxCode_FormTemplate_ServiceNotReady"); return; }
        var id = SelectedTemplateId();
        if (id.Length == 0) { StatusText.Text = UxText.Get("UxCode_FormTemplate_UsableTemplateRequired"); return; }
        ClearErrors();
        if (!RequireConfirm(UxText.Get("UxCode_FormTemplate_StartOrderWhat"))) return;
        var res = vm.TemplateStart(id, true);
        if (res.Value is not { } r)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = UxText.Get("UxCode_FormTemplate_StartOrderFailed");
            return;
        }
        StatusText.Text = FormTemplateText.TemplateStartStatus(r);
        DigestText.Text = FormTemplateText.TemplateStartDigest(r);
    }

    private void OnOpenOrders(object sender, RoutedEventArgs e)
    {
        Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current);
    }

    private void OnOpenSample(object sender, RoutedEventArgs e)
    {
        if (_svc.FormTemplates is null || Vm is not { } vm) { StatusText.Text = UxText.Get("UxCode_FormTemplate_ServiceNotReady"); return; }
        var id = SelectedSampleId();
        if (id.Length == 0) { StatusText.Text = UxText.Get("UxCode_FormTemplate_UsableSampleRequired"); return; }
        ClearErrors();
        if (!RequireConfirm(UxText.Get("UxCode_FormTemplate_OpenSampleWhat"))) return;
        var res = vm.SampleOpen(id, true);
        if (res.Value is not { } r)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = UxText.Get("UxCode_FormTemplate_OpenSampleFailed");
            return;
        }
        StatusText.Text = FormTemplateText.SampleOpenStatus(r);
        DigestText.Text = FormTemplateText.SampleOpenDigest(r);
    }

    private void OnVerifySample(object sender, RoutedEventArgs e)
    {
        if (_svc.FormTemplates is null || Vm is not { } vm) { StatusText.Text = UxText.Get("UxCode_FormTemplate_ServiceNotReady"); return; }
        var id = SelectedSampleId();
        if (id.Length == 0) { StatusText.Text = UxText.Get("UxCode_FormTemplate_UsableSampleRequired"); return; }
        ClearErrors();
        StatusText.Text = UxText.Get("UxCode_FormTemplate_VerifyingSample");
        var res = vm.SampleVerify(id);
        if (res.Value is not { } r)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = UxText.Get("UxCode_FormTemplate_VerifySampleFailed");
            return;
        }
        var passed = r.Passed;
        foreach (var it in r.Issues) IssueList.Items.Add(FormTemplateText.VerifyIssueLine(it));
        TemplateDetailText.Text = FormTemplateText.VerifyDetail(r);
        StatusText.Text = FormTemplateText.VerifyStatus(r);
        DigestText.Text = FormTemplateText.VerifyDigest(r);
        if (!passed && ErrorText.Text.Length == 0) ErrorText.Text = UxText.Get("UxCode_FormTemplate_VerifyNotPassed");
    }

    private void OnExportSample(object sender, RoutedEventArgs e)
    {
        if (_svc.FormTemplates is null || Vm is not { } vm) { StatusText.Text = UxText.Get("UxCode_FormTemplate_ServiceNotReady"); return; }
        var idx = SampleList.SelectedIndex;
        if (idx < 0 || idx >= _samples.Count) { StatusText.Text = UxText.Get("UxCode_FormTemplate_UsableSampleRequired"); return; }
        var id = SelectedSampleId();
        var fmt = FormTemplateText.SelectExportFormat(_samples[idx]);
        ClearErrors();
        if (!RequireConfirm(UxText.Get("UxCode_FormTemplate_ExportSampleWhat"))) return;
        StatusText.Text = UxText.Format("UxCode_FormTemplate_ExportingSampleFormat", id, fmt);
        var res = vm.SampleExport(id, fmt, true);
        if (res.Value is not { } r)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = UxText.Get("UxCode_FormTemplate_ExportSampleFailed");
            return;
        }
        SampleDetailText.Text = FormTemplateText.ExportDetail(r);
        StatusText.Text = FormTemplateText.ExportStatus(r);
        DigestText.Text = FormTemplateText.ExportDigest(r);
    }
}
