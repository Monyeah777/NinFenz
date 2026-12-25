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
        RootText.Text = "数据根：" + (_svc.FormTemplates?.Root ?? "(未就绪)") +
            " · 来源：builtin 模板/样例 + <root>/domain_packs/installed/<pack>/{templates,samples}/*.json（source/pack/path/digest 可追）";
        RefreshAll();
    }

    private void RefreshAll()
    {
        if (_svc.FormTemplates is null || Vm is not { } vm)
        {
            StatusText.Text = "形态模板服务未就绪：" + (_svc.Error ?? "请稍后重试");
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
            StatusText.Text = "读取模板注册表失败（见错误与修复）";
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
            StatusText.Text = "读取样例注册表失败（见错误与修复）";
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
        if (idx < 0 || idx >= _templates.Count) { StatusText.Text = "请先选择一个模板（CONFLICT/INVALID/缺模板行不可起手）"; return; }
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
            StatusText.Text = "读取模板详情失败";
            return;
        }
        TemplateDetailText.Text = FormTemplateText.TemplateDetail(view);
        StatusText.Text = "模板详情已加载：" + id + "（只读；勾选确认后可按此形态开一单）";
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
            StatusText.Text = "读取样例详情失败";
            return;
        }
        SampleDetailText.Text = FormTemplateText.SampleDetail(view);
        StatusText.Text = "样例详情已加载：" + id + "（只读；可打开/验证；导出与打开需勾选确认）";
        DigestText.Text = FormTemplateText.SampleDetailDigest(view);
    }

    private void OnShowSample(object sender, RoutedEventArgs e)
    {
        var idx = SampleList.SelectedIndex;
        if (idx < 0 || idx >= _samples.Count) { StatusText.Text = "请先选择一个样例（CONFLICT/INVALID 行不可用）"; return; }
        ShowSampleFor(idx);
    }

    private bool RequireConfirm(string what)
    {
        if (ConfirmCheck.IsChecked == true) return true;
        StatusText.Text = "需确认：" + what + " 是写操作——请先勾选「我确认写入」（模板/样例只读，不被修改；写需 consent + edit grant）";
        return false;
    }

    private void OnStartFromTemplate(object sender, RoutedEventArgs e)
    {
        if (_svc.FormTemplates is null || Vm is not { } vm) { StatusText.Text = "服务未就绪"; return; }
        var id = SelectedTemplateId();
        if (id.Length == 0) { StatusText.Text = "请先选择一个可用模板（CONFLICT/INVALID/缺模板行不可起手）"; return; }
        ClearErrors();
        if (!RequireConfirm("以此形态开一单")) return;
        var res = vm.TemplateStart(id, true);
        if (res.Value is not { } r)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = "开单失败（见错误与修复；不会留下半成品订单）";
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
        if (_svc.FormTemplates is null || Vm is not { } vm) { StatusText.Text = "服务未就绪"; return; }
        var id = SelectedSampleId();
        if (id.Length == 0) { StatusText.Text = "请先选择一个可用样例"; return; }
        ClearErrors();
        if (!RequireConfirm("打开样例（写入订单 store）")) return;
        var res = vm.SampleOpen(id, true);
        if (res.Value is not { } r)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = "打开样例失败（不覆盖内容不同的旧单；不改样例）";
            return;
        }
        StatusText.Text = FormTemplateText.SampleOpenStatus(r);
        DigestText.Text = FormTemplateText.SampleOpenDigest(r);
    }

    private void OnVerifySample(object sender, RoutedEventArgs e)
    {
        if (_svc.FormTemplates is null || Vm is not { } vm) { StatusText.Text = "服务未就绪"; return; }
        var id = SelectedSampleId();
        if (id.Length == 0) { StatusText.Text = "请先选择一个可用样例"; return; }
        ClearErrors();
        StatusText.Text = "正在验证样例（只读：真实 order-check + can-build + 临时 export 比对 expected）…";
        var res = vm.SampleVerify(id);
        if (res.Value is not { } r)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = "样例验证失败（见错误与修复）";
            return;
        }
        var passed = r.Passed;
        foreach (var it in r.Issues) IssueList.Items.Add(FormTemplateText.VerifyIssueLine(it));
        TemplateDetailText.Text = FormTemplateText.VerifyDetail(r);
        StatusText.Text = FormTemplateText.VerifyStatus(r);
        DigestText.Text = FormTemplateText.VerifyDigest(r);
        if (!passed && ErrorText.Text.Length == 0) ErrorText.Text = "样例验证不通过：NF-FT-015（按 issues 的 path/fix 修样例/文档/build 或重建 expected）";
    }

    private void OnExportSample(object sender, RoutedEventArgs e)
    {
        if (_svc.FormTemplates is null || Vm is not { } vm) { StatusText.Text = "服务未就绪"; return; }
        var idx = SampleList.SelectedIndex;
        if (idx < 0 || idx >= _samples.Count) { StatusText.Text = "请先选择一个可用样例"; return; }
        var id = SelectedSampleId();
        var fmt = FormTemplateText.SelectExportFormat(_samples[idx]);
        ClearErrors();
        if (!RequireConfirm("导出样例")) return;
        StatusText.Text = "正在导出样例 " + id + " → " + fmt + "（真实 export，校验文件/manifest/expected）…";
        var res = vm.SampleExport(id, fmt, true);
        if (res.Value is not { } r)
        {
            ErrorText.Text = Err(res.Response);
            StatusText.Text = "导出样例失败（不假报成功；见错误与修复）";
            return;
        }
        SampleDetailText.Text = FormTemplateText.ExportDetail(r);
        StatusText.Text = FormTemplateText.ExportStatus(r);
        DigestText.Text = FormTemplateText.ExportDigest(r);
    }
}
