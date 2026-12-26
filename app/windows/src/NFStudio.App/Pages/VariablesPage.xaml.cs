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
/// freeze/refresh 仅显式勾选确认 + 非空原因（NF-VAR-005、NF-VAR-006）；键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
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
        RootText.Text = UxText.Format("UxCode_Variables_RootTextFormat",
            _svc.Variables?.Root ?? UxText.Get("UxCode_Variables_RootNotReady"));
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
        if (_svc.Variables is null) { ErrorText.Text = UxText.Format("UxCode_Variables_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Variables_TryAgainLater")); return; }
        var res = _svc.Variables.Resolve(VarsBox.Text ?? "", (AtBox.Text ?? "").Trim());
        var m = VariablesViewParser.Manifest(res);
        if (m is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Variables_ResolveFailedStatus"); return; }
        ClearDisplay();
        ShowManifest(m);
        ErrorText.Text = "";
        StatusText.Text = VariablesPageText.ResolveStatus(m);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = UxText.Format("UxCode_Variables_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Variables_TryAgainLater")); return; }
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) id = "active";
        var res = _svc.Variables.Show(id);
        var m = VariablesViewParser.Manifest(res);
        if (m is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Variables_ShowFailedStatus"); return; }
        ClearDisplay();
        ShowManifest(m);
        ErrorText.Text = "";
        StatusText.Text = VariablesPageText.ShowStatus();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = UxText.Format("UxCode_Variables_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Variables_TryAgainLater")); return; }
        var res = _svc.Variables.List();
        var lv = VariablesViewParser.Listing(res);
        if (lv is null) { ErrorText.Text = Err(res); return; }
        ManifestText.Text = VariablesPageText.Listing(lv);
        ErrorText.Text = "";
        StatusText.Text = VariablesPageText.ListStatus();
    }

    private void OnUsage(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = UxText.Format("UxCode_Variables_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Variables_TryAgainLater")); return; }
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) id = "active";
        var res = _svc.Variables.Usage(id, (RunDirBox.Text ?? "").Trim());
        var u = VariablesViewParser.Usage(res);
        if (u is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Variables_UsageFailedStatus"); return; }
        UsageText.Text = VariablesPageText.Usage(u);
        ErrorText.Text = "";
        StatusText.Text = VariablesPageText.UsageStatus();
    }

    private void OnAudit(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = UxText.Format("UxCode_Variables_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Variables_TryAgainLater")); return; }
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) id = "active";
        var res = _svc.Variables.Audit(id, (RunDirBox.Text ?? "").Trim());
        var a = VariablesViewParser.Audit(res);
        if (a is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Variables_AuditFailedStatus"); return; }
        AuditText.Text = VariablesPageText.Audit(a);
        ErrorText.Text = "";
        StatusText.Text = VariablesPageText.AuditStatus(a);
    }

    private bool CheckWriteGate()
    {
        if (WriteConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = UxText.Get("UxCode_Variables_NfVar005ConfirmRequiredError");
            StatusText.Text = UxText.Get("UxCode_Variables_NotWrittenNoConfirm");
            return false;
        }
        if ((ReasonBox.Text ?? "").Trim().Length == 0)
        {
            ErrorText.Text = UxText.Get("UxCode_Variables_NfVar006ReasonRequiredError");
            StatusText.Text = UxText.Get("UxCode_Variables_NotWrittenEmptyReason");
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
        if (_svc.Variables is null) { ErrorText.Text = UxText.Format("UxCode_Variables_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Variables_TryAgainLater")); return; }
        if (!CheckWriteGate()) return;
        var res = _svc.Variables.Freeze(VarsBox.Text ?? "", (AtBox.Text ?? "").Trim(), true, (ReasonBox.Text ?? "").Trim());
        var r = VariablesViewParser.Receipt(res);
        if (r is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Variables_FreezeFailedStatus"); return; }
        ErrorText.Text = "";
        ShowReceipt(r);
    }

    private void OnRefresh(object sender, RoutedEventArgs e)
    {
        if (_svc.Variables is null) { ErrorText.Text = UxText.Format("UxCode_Variables_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Variables_TryAgainLater")); return; }
        if (!CheckWriteGate()) return;
        var res = _svc.Variables.Refresh(VarsBox.Text ?? "", (AtBox.Text ?? "").Trim(), true, (ReasonBox.Text ?? "").Trim());
        var r = VariablesViewParser.Receipt(res);
        if (r is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Variables_RefreshFailedStatus"); return; }
        ErrorText.Text = "";
        ShowReceipt(r);
    }
}
