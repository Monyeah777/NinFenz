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
        RootText.Text = "数据根：" + (_svc.InputLocks?.Root ?? "(未就绪)") +
            " · input-lock build 读取 order.inputs 对应真实文件（相对 root）；不自动填 digest；保存写入 input-locks/<order>/";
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
        if (oid.Length == 0) { ErrorText.Text = "[NF-FPR-014] 需要生产单 id（po_...）；修复：先在订单页建单并绑定真实输入"; StatusText.Text = "未构建：缺订单 id"; return; }
        var res = _svc.InputLocks.Build(oid);
        if (InputLockViewParser.Lock(res) is not InputLockSnapshot snapshot)
        {
            ShowInputLockFailure(Err(res));
            StatusText.Text = "构建失败：输入缺失、内容不符或文件缺失；不会自动补全输入";
            return;
        }
        ShowLock(snapshot);
        StatusText.Text = "已构建输入指纹锁（只读）：已校验每个输入槽位的实际内容，可继续复核或比较";
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.InputLocks is null) { ShowInputLockServiceUnavailable(); return; }
        ClearDisplay();
        var oid = (OrderIdBox.Text ?? "").Trim();
        if (oid.Length == 0) { ErrorText.Text = "[NF-FPR-014] 需要生产单 id 才能显示已保存/最新 run 的锁"; StatusText.Text = "未显示：缺订单 id"; return; }
        var res = _svc.InputLocks.Show(oid);
        if (InputLockViewParser.Lock(res) is not InputLockSnapshot snapshot)
        {
            ShowInputLockFailure(Err(res));
            StatusText.Text = "没有可显示的已保存输入指纹锁，请先构建或保存一份";
            return;
        }
        ShowLock(snapshot);
        StatusText.Text = "已显示已保存 head / 最新 run 的输入指纹锁（只读）";
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_svc.InputLocks is null) { ShowInputLockServiceUnavailable(); return; }
        var snapshot = _vm.Current;
        if (snapshot is null) { ErrorText.Text = "[NF-FPR-016] 先构建或显示出输入指纹锁再保存"; StatusText.Text = "未保存：没有当前锁"; return; }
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
        StatusText.Text = "保存被拒绝或失败：请勾选确认并填写非空原因；未写入任何内容";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.InputLocks is null) { ShowInputLockServiceUnavailable(); return; }
        var snapshot = _vm.Current;
        if (snapshot is null) { ErrorText.Text = "[NF-FPR-016] 先构建或显示出输入指纹锁再复核"; StatusText.Text = "未复核：没有当前锁"; return; }
        var res = _svc.InputLocks.Verify(snapshot.Document);
        if (InputLockViewParser.Verified(res) is not InputLockVerifyView rep)
        {
            VerifyResultText.Text = Err(res);
            StatusText.Text = "复核失败（核心直接报错）";
            return;
        }
        VerifyResultText.Text = InputLockPageText.VerifyReport(rep);
        if (rep.Ok) { ErrorText.Text = ""; HideErrorViews(); StatusText.Text = "输入指纹锁复核通过（ok=true；给 root 时已逐条现场重算实际内容）"; }
        else { ErrorText.Text = "[NF-FPR-020] 输入指纹锁复核失败/被改：看 issues 的 code/path/message/fix；不得把失败当通过"; StatusText.Text = "输入指纹锁复核失败（被改/过期/内容不符）"; }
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
            ErrorText.Text = "[NF-FPR-016] 读取输入指纹锁文件失败：" + ex.Message + " · 修复：给 run 目录（含 input-lock.json）或 nf-input-fingerprint-lock/1 JSON 文件";
            return;
        }
        if (fromLock is null || toLock is null)
        {
            ErrorText.Text = "[NF-FPR-023] 找不到旧/新输入指纹锁文件；修复：给两次 run 目录或两份锁 JSON 文件";
            StatusText.Text = "未比较：缺一份锁";
            return;
        }
        var res = _svc.InputLocks.Diff(fromLock, toLock);
        if (InputLockViewParser.Diff(res) is not InputLockDiffView diff)
        {
            ShowInputLockDiffFailure(Err(res));
            StatusText.Text = "diff 失败（坏锁/被改锁不能拿来比较）";
            return;
        }
        DiffSummaryText.Text = InputLockPageText.DiffSummary(diff);
        var lines = InputLockPageText.DiffChangeLines(diff);
        AddLines(DiffList, lines);
        if (lines.Count == 0) ShowDiffEmpty(); else HideDiffEmpty();
        StatusText.Text = "已比较两份输入指纹锁：按槽位对比了新增、删除与变化";
    }
}

// UX 术语清理保留的错误码对照锚点：NF-FPR-030
