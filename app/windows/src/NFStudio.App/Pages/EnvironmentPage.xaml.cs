using System;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.Environment;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-41 环境指纹 Studio 页（静态面）：经 EnvironmentService 调同一核心 op
/// environment-capture / environment-diff / environment-show / environment-list / environment-save / environment-rebuild。
/// 显示 OS/arch/core/locale/timezone/fonts[] 清单与 environment_digest；[DIFF]/[EQUAL] 字段级差异文字标记；
/// 显式覆盖 locale/timezone（或对齐基线）重跑并显示 classification（environment_difference vs content_difference）与原因；
/// 保存快照仅显式勾选确认 + 非空原因（NF-ENV-005/006）。键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// A-02：读/展示路径经 Domain/Environment 的 typed view + EnvironmentViewParser + EnvironmentPageViewModel；页面不碰 JSON 节点。
/// </summary>
public sealed partial class EnvironmentPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly EnvironmentPageViewModel _vm = new();

    public EnvironmentPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_Environment_RootTextFormat",
            _svc.Environments?.Root ?? UxText.Get("UxCode_Environment_RootNotReady"));
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnOrderIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnRebuild(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _vm.ClearCurrent();
        ErrorText.Text = "";
        EnvironmentText.Text = "";
        DigestText.Text = "";
        DiffText.Text = "";
        ClassificationText.Text = "";
        BaselineText.Text = "";
        FontsList.Items.Clear();
    }

    private void ShowFingerprint(EnvironmentFingerprintView fp)
    {
        EnvironmentText.Text = EnvironmentPageText.Fingerprint(fp);
        DigestText.Text = EnvironmentPageText.Digest(fp);
        FontsList.Items.Clear();
        foreach (var line in EnvironmentPageText.FontLines(fp)) FontsList.Items.Add(line);
    }

    private void OnCapture(object sender, RoutedEventArgs e)
    {
        if (_svc.Environments is null) { ErrorText.Text = UxText.Format("UxCode_Environment_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Environment_TryAgainLater")); return; }
        var res = _svc.Environments.Capture((LocaleBox.Text ?? "").Trim(), (TimezoneBox.Text ?? "").Trim());
        var fp = EnvironmentViewParser.Fingerprint(res);
        if (fp is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Environment_CaptureFailedStatus"); return; }
        _vm.AcceptCapture(fp);
        ErrorText.Text = "";
        ShowFingerprint(fp);
        StatusText.Text = EnvironmentPageText.CaptureStatus(fp);
    }

    private void OnDiff(object sender, RoutedEventArgs e)
    {
        if (_svc.Environments is null || _vm.Current is null || _vm.Previous is null ||
            _vm.PreviousRaw is not { } oldRaw || _vm.CurrentRaw is not { } newRaw)
        { ErrorText.Text = UxText.Get("UxCode_Environment_DiffNeedsTwoCapturesError"); StatusText.Text = UxText.Get("UxCode_Environment_DiffNeedsTwoCapturesStatus"); return; }
        var res = _svc.Environments.Diff(oldRaw, newRaw);
        var d = EnvironmentViewParser.Diff(res);
        if (d is null) { ErrorText.Text = Err(res); return; }
        DiffText.Text = EnvironmentPageText.Diff(d);
        ErrorText.Text = "";
        StatusText.Text = EnvironmentPageText.DiffStatus(d);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.Environments is null) { ErrorText.Text = UxText.Format("UxCode_Environment_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Environment_TryAgainLater")); return; }
        var res = _svc.Environments.List();
        var lv = EnvironmentViewParser.Listing(res);
        if (lv is null) { ErrorText.Text = Err(res); return; }
        DiffText.Text = EnvironmentPageText.Listing(lv);
        ErrorText.Text = "";
        StatusText.Text = EnvironmentPageText.ListStatus();
    }

    private void OnRebuild(object sender, RoutedEventArgs e)
    {
        if (_svc.Environments is null) { ErrorText.Text = UxText.Format("UxCode_Environment_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Environment_TryAgainLater")); return; }
        var oid = (OrderIdBox.Text ?? "").Trim();
        if (oid.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Environment_RebuildOrderIdRequiredError"); StatusText.Text = UxText.Get("UxCode_Environment_RebuildOrderIdRequiredStatus"); return; }
        var res = _svc.Environments.Rebuild(oid, (LocaleBox.Text ?? "").Trim(), (TimezoneBox.Text ?? "").Trim(), AlignBaselineCheck.IsChecked == true);
        var rep = EnvironmentViewParser.Rebuild(res);
        if (rep is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Environment_RebuildFailedStatus"); return; }
        var cls = rep.Classification;
        ClassificationText.Text = (cls == "environment_difference" ? UxText.Get("UxCode_Environment_ClassEnvironmentDifference") :
            cls == "content_difference" ? UxText.Get("UxCode_Environment_ClassContentDifference") :
            cls == "environment_only" ? UxText.Get("UxCode_Environment_ClassEnvironmentOnly") :
            cls == "identical" ? UxText.Get("UxCode_Environment_ClassIdentical") :
            cls == "unclassified" ? UxText.Get("UxCode_Environment_ClassUnclassified") :
            cls == "blocked" ? UxText.Get("UxCode_Environment_ClassBlocked") : cls) +
            " · verdict=" + rep.Verdict + " · comparison=" + (rep.Environment?.Comparison ?? "") +
            " · effective_changed_fields=" + (rep.Environment?.EffectiveChangedFields ?? "") +
            UxText.Get("UxCode_Environment_RebuildReasonPrefix") + (rep.Environment?.Reason ?? "");
        BaselineText.Text = EnvironmentPageText.Baseline(rep);
        DiffText.Text = EnvironmentPageText.RebuildDiff(rep);
        ErrorText.Text = EnvironmentPageText.Blockers(rep);
        StatusText.Text = EnvironmentPageText.RebuildStatus(rep);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.Environments is null) { ErrorText.Text = UxText.Format("UxCode_Environment_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Environment_TryAgainLater")); return; }
        var id = (EnvIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Environment_EnvIdRequiredError"); return; }
        var res = _svc.Environments.Show(id);
        var fp = EnvironmentViewParser.Fingerprint(res);
        if (fp is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Environment_ShowFailedStatus"); return; }
        ClearDisplay();
        _vm.AcceptShown(fp);
        ShowFingerprint(fp);
        ErrorText.Text = "";
        StatusText.Text = EnvironmentPageText.ShowStatus();
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_svc.Environments is null) { ErrorText.Text = UxText.Format("UxCode_Environment_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Environment_TryAgainLater")); return; }
        if (_vm.Current is null || _vm.CurrentRaw is not { } fingerprint) { ErrorText.Text = UxText.Get("UxCode_Environment_SaveNeedsFingerprintError"); return; }
        var confirm = SaveConfirmCheck.IsChecked == true;
        var reason = (SaveReasonBox.Text ?? "").Trim();
        if (!confirm) { ErrorText.Text = UxText.Get("UxCode_Environment_SaveConfirmRequiredError"); StatusText.Text = UxText.Get("UxCode_Environment_SaveConfirmRequiredStatus"); return; }
        if (reason.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Environment_SaveReasonRequiredError"); StatusText.Text = UxText.Get("UxCode_Environment_SaveReasonRequiredStatus"); return; }
        var res = _svc.Environments.Save(fingerprint, confirm, reason);
        var sv = EnvironmentViewParser.Save(res);
        if (sv is null) { ErrorText.Text = Err(res); StatusText.Text = UxText.Get("UxCode_Environment_SaveFailedStatus"); return; }
        ErrorText.Text = "";
        StatusText.Text = EnvironmentPageText.Saved(sv);
    }
}
