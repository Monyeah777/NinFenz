using System;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.Variables;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-44 可变项声明（确定性开关）Studio 页（静态面）：经 VariablesService 调同一核心 op
/// var-resolve / var-show / var-list / var-usage / var-audit / var-freeze / var-refresh。
/// 显示变量清单（name/value/kind/timezone/frozen/source/seed/draw）与 used_by 使用位置（哪里用了「今天」）；
/// usage 给 [RESOLVED]/[UNRESOLVED]/[UNVERIFIED] 文字标记；audit 给 NF-VAR-020/021/022；
/// freeze/refresh 仅显式勾选确认 + 非空原因（NF-VAR-005/006）；键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// A-02：读/展示路径经 Domain/Variables 的 typed view + VariablesViewParser + VariablesPageViewModel；页面不碰 JSON 节点。
/// </summary>
public sealed partial class VariablesPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly VariablesPageViewModel _vm = new();

    public VariablesPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.Variables?.Root ?? "(未就绪)") +
            " · resolve/show/list/usage/audit/diff 只读不写数据根；只有 freeze/refresh 写 root/runtime-variables/{active,declaration,<rv_id>}.json";
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnAtKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnResolve(sender, e); e.Handled = true; }
    }

    private void OnReasonKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnFreeze(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _vm.ClearCurrent();
        ErrorText.Text = "";
        ManifestText.Text = "";
        DigestText.Text = "";
        UsageText.Text = "";
        AuditText.Text = "";
        VariablesList.Items.Clear();
    }

    private void ShowManifest(VariableManifestView m)
    {
        _vm.AcceptManifest(m);
        var display = VariablesPageText.Manifest(m);
        ManifestText.Text = display.Text;
        VariablesList.Items.Clear();
        foreach (var line in display.ListItems) VariablesList.Items.Add(line);
        DigestText.Text = VariablesPageText.Digest(m);
    }

    private void OnResolve(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var res = _svc.Variables.Resolve(VarsBox.Text ?? "", (AtBox.Text ?? "").Trim());
        var m = VariablesViewParser.Manifest(res);
        if (m is null) { ErrorText.Text = Err(res); StatusText.Text = "解析失败（见错误码与修复）"; return; }
        ClearDisplay();
        ShowManifest(m);
        ErrorText.Text = "";
        StatusText.Text = VariablesPageText.ResolveStatus(m);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) id = "active";
        var res = _svc.Variables.Show(id);
        var m = VariablesViewParser.Manifest(res);
        if (m is null) { ErrorText.Text = Err(res); StatusText.Text = "显示失败：清单不存在/被改/不自洽"; return; }
        ClearDisplay();
        ShowManifest(m);
        ErrorText.Text = "";
        StatusText.Text = VariablesPageText.ShowStatus();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var res = _svc.Variables.List();
        var lv = VariablesViewParser.Listing(res);
        if (lv is null) { ErrorText.Text = Err(res); return; }
        ManifestText.Text = VariablesPageText.Listing(lv);
        ErrorText.Text = "";
        StatusText.Text = VariablesPageText.ListStatus();
    }

    private void OnUsage(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) id = "active";
        var res = _svc.Variables.Usage(id, (RunDirBox.Text ?? "").Trim());
        var u = VariablesViewParser.Usage(res);
        if (u is null) { ErrorText.Text = Err(res); StatusText.Text = "usage 失败（见错误码与修复）"; return; }
        UsageText.Text = VariablesPageText.Usage(u);
        ErrorText.Text = "";
        StatusText.Text = VariablesPageText.UsageStatus();
    }

    private void OnAudit(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) id = "active";
        var res = _svc.Variables.Audit(id, (RunDirBox.Text ?? "").Trim());
        var a = VariablesViewParser.Audit(res);
        if (a is null) { ErrorText.Text = Err(res); StatusText.Text = "审计失败（见错误码与修复）"; return; }
        AuditText.Text = VariablesPageText.Audit(a);
        ErrorText.Text = "";
        StatusText.Text = VariablesPageText.AuditStatus(a);
    }

    private bool CheckWriteGate()
    {
        if (WriteConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = "[NF-VAR-005] 冻结/刷新运行时变量被拒绝：缺少显式确认（勾选确认框）；修复：看清单后勾选确认并填原因再试";
            StatusText.Text = "未写入：缺确认";
            return false;
        }
        if ((ReasonBox.Text ?? "").Trim().Length == 0)
        {
            ErrorText.Text = "[NF-VAR-006] 冻结/刷新运行时变量被拒绝：原因不能为空；修复：填写非空原因";
            StatusText.Text = "未写入：空原因";
            return false;
        }
        return true;
    }

    private void ShowReceipt(VariableReceiptView r)
    {
        if (r.Manifest is not null) ShowManifest(r.Manifest);
        StatusText.Text = VariablesPageText.Receipt(r);
    }

    private void OnFreeze(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        if (!CheckWriteGate()) return;
        var res = _svc.Variables.Freeze(VarsBox.Text ?? "", (AtBox.Text ?? "").Trim(), true, (ReasonBox.Text ?? "").Trim());
        var r = VariablesViewParser.Receipt(res);
        if (r is null) { ErrorText.Text = Err(res); StatusText.Text = "冻结失败：见错误码与修复（旧快照不覆盖/被改拒绝）"; return; }
        ErrorText.Text = "";
        ShowReceipt(r);
    }

    private void OnRefresh(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        if (!CheckWriteGate()) return;
        var res = _svc.Variables.Refresh(VarsBox.Text ?? "", (AtBox.Text ?? "").Trim(), true, (ReasonBox.Text ?? "").Trim());
        var r = VariablesViewParser.Receipt(res);
        if (r is null) { ErrorText.Text = Err(res); StatusText.Text = "刷新失败：见错误码与修复"; return; }
        ErrorText.Text = "";
        ShowReceipt(r);
    }
}
