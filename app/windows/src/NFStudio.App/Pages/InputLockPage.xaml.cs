using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.InputLock;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-38 输入指纹锁 Studio 页（静态面）：经 InputLockService 调同一核心 op
/// input-lock-build / input-lock-show / input-lock-verify / input-lock-diff / input-lock-save。
/// entries 表显示 slot/kind/uri/digest/bytes/source；diff 行 [ADDED]/[REMOVED]/[CHANGED]/[EQUAL] 文字标记；
/// verify issues 红色文字 + LiveSetting；缺 digest 等错误显示 code/message/fix 不崩溃。
/// 保存仅显式勾选确认 + 非空原因才发 input-lock-save（写 op，consent）。
/// 键盘 AccessKey/Tab/Enter + 读屏 AutomationProperties.Name/LiveSetting（本机 WinUI 构建/UI smoke/读屏未跑，§10 登记）。
/// A-02：读/展示/比较路径经 Domain/InputLock 的 typed view + InputLockViewParser + InputLockPageViewModel；页面不碰 JSON 节点。
/// </summary>
public sealed partial class InputLockPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly InputLockPageViewModel _vm = new();

    public InputLockPage()
    {
        InitializeComponent();
    }


    private static void AddLines(ListView list, IEnumerable<string> lines)
    {
        list.Items.Clear();
        foreach (var line in lines) list.Items.Add(line);
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_InputLock_RootTextFormat",
            _svc.InputLocks?.Root ?? UxText.Get("UxCode_InputLock_RootNotReady"));
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnOrderIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnBuild(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _vm.Clear();
        ErrorText.Text = "";
        LockDigestText.Text = "";
        VerifyResultText.Text = "";
        DiffSummaryText.Text = "";
        EntriesList.Items.Clear();
        DiffList.Items.Clear();
        ResetStateViews();
    }

    private void ShowLock(InputLockSnapshot snapshot)
    {
        _vm.AcceptLock(snapshot);
        LockDigestText.Text = InputLockPageText.LockHeader(snapshot.View);
        var lines = InputLockPageText.EntryLines(snapshot.View);
        AddLines(EntriesList, lines);
        if (lines.Count == 0) ShowEntriesEmpty(); else HideEntriesEmpty();
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (_svc.InputLocks is null) { ShowInputLockServiceUnavailable(); return; }
        ClearDisplay();
        var oid = (OrderIdBox.Text ?? "").Trim();
        if (oid.Length == 0) { ErrorText.Text = UxText.Get("UxCode_InputLock_BuildNeedsOrderIdError"); StatusText.Text = UxText.Get("UxCode_InputLock_NotBuiltNoOrderId"); return; }
        var res = _svc.InputLocks.Build(oid);
        if (InputLockViewParser.Lock(res) is not InputLockSnapshot snapshot)
        {
            ShowInputLockFailure(Err(res));
            StatusText.Text = UxText.Get("UxCode_InputLock_BuildFailedStatus");
            return;
        }
        ShowLock(snapshot);
        StatusText.Text = UxText.Get("UxCode_InputLock_BuiltStatus");
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.InputLocks is null) { ShowInputLockServiceUnavailable(); return; }
        ClearDisplay();
        var oid = (OrderIdBox.Text ?? "").Trim();
        if (oid.Length == 0) { ErrorText.Text = UxText.Get("UxCode_InputLock_ShowNeedsOrderIdError"); StatusText.Text = UxText.Get("UxCode_InputLock_NotShownNoOrderId"); return; }
        var res = _svc.InputLocks.Show(oid);
        if (InputLockViewParser.Lock(res) is not InputLockSnapshot snapshot)
        {
            ShowInputLockFailure(Err(res));
            StatusText.Text = UxText.Get("UxCode_InputLock_NothingToShow");
            return;
        }
        ShowLock(snapshot);
        StatusText.Text = UxText.Get("UxCode_InputLock_ShownStatus");
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_svc.InputLocks is null) { ShowInputLockServiceUnavailable(); return; }
        var snapshot = _vm.Current;
        if (snapshot is null) { ErrorText.Text = UxText.Get("UxCode_InputLock_SaveNeedsLockError"); StatusText.Text = UxText.Get("UxCode_InputLock_NotSavedNoLock"); return; }
        var confirm = SaveConfirmCheck.IsChecked == true;
        var reason = (SaveReasonBox.Text ?? "").Trim();
        var res = _svc.InputLocks.Save(snapshot.Document, confirm, reason);
        if (InputLockViewParser.Saved(res) is InputLockSavedView saved)
        {
            ErrorText.Text = "";
            HideErrorViews();
            StatusText.Text = InputLockPageText.SaveStatus(saved);
            return;
        }
        ErrorText.Text = Err(res);
        StatusText.Text = UxText.Get("UxCode_InputLock_SaveRejectedStatus");
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.InputLocks is null) { ShowInputLockServiceUnavailable(); return; }
        var snapshot = _vm.Current;
        if (snapshot is null) { ErrorText.Text = UxText.Get("UxCode_InputLock_VerifyNeedsLockError"); StatusText.Text = UxText.Get("UxCode_InputLock_NotVerifiedNoLock"); return; }
        var res = _svc.InputLocks.Verify(snapshot.Document);
        if (InputLockViewParser.Verified(res) is not InputLockVerifyView rep)
        {
            VerifyResultText.Text = Err(res);
            StatusText.Text = UxText.Get("UxCode_InputLock_VerifyCoreFailedStatus");
            return;
        }
        VerifyResultText.Text = InputLockPageText.VerifyReport(rep);
        if (rep.Ok) { ErrorText.Text = ""; HideErrorViews(); StatusText.Text = UxText.Get("UxCode_InputLock_VerifyPassedStatus"); }
        else { ErrorText.Text = UxText.Get("UxCode_InputLock_NfFpr020VerifyFailedError"); StatusText.Text = UxText.Get("UxCode_InputLock_VerifyFailedStatus"); }
    }

    private void OnDiff(object sender, RoutedEventArgs e)
    {
        if (_svc.InputLocks is null) { ShowInputLockServiceUnavailable(); return; }
        ErrorText.Text = "";
        HideDiffStateViews();
        DiffList.Items.Clear();
        DiffSummaryText.Text = "";
        InputLockDocument? fromLock, toLock;
        try
        {
            fromLock = InputLockDocument.LoadFile(FromPathBox.Text ?? "");
            toLock = InputLockDocument.LoadFile(ToPathBox.Text ?? "");
        }
        catch (Exception ex)
        {
            ErrorText.Text = UxText.Format("UxCode_InputLock_ReadLockFileFailedFormat", ex.Message);
            return;
        }
        if (fromLock is null || toLock is null)
        {
            ErrorText.Text = UxText.Get("UxCode_InputLock_NfFpr023LockFileNotFoundError");
            StatusText.Text = UxText.Get("UxCode_InputLock_NotDiffedMissingLock");
            return;
        }
        var res = _svc.InputLocks.Diff(fromLock, toLock);
        if (InputLockViewParser.Diff(res) is not InputLockDiffView diff)
        {
            ShowInputLockDiffFailure(Err(res));
            StatusText.Text = UxText.Get("UxCode_InputLock_DiffFailedStatus");
            return;
        }
        DiffSummaryText.Text = InputLockPageText.DiffSummary(diff);
        var lines = InputLockPageText.DiffChangeLines(diff);
        AddLines(DiffList, lines);
        if (lines.Count == 0) ShowDiffEmpty(); else HideDiffEmpty();
        StatusText.Text = UxText.Get("UxCode_InputLock_DiffDoneStatus");
    }
}

// UX 术语清理保留的错误码对照锚点：NF-FPR-030
