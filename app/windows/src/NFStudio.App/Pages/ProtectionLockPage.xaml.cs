using System;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.ProtectionLock;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-61 锁定槽位 / 保护对象 Studio 页（静态面）：经 ProtectionLockService 调同一核心 op：
/// protection-lock-list / show / digest / check-change（只读）与 protection-lock-create / release（写 op：confirm + 非空 reason + 具名人类 by）。
/// 列表显示 id/kind/path/原因/锁定人/状态/stale/释放留痕；release 保留记录与 previous_lock_digests 链；check-change 显示阻塞提示（锁 id/原因/路径/fix）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （WinUI 构建 / UI smoke / 屏幕读屏器未实机跑，方案 §10 如实登记。）
/// A-02：读/展示路径经 Domain/ProtectionLock 的 typed view + ProtectionLockViewParser + ProtectionLockPageViewModel；页面不碰 JSON 节点。
/// </summary>
public sealed partial class ProtectionLockPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly ProtectionLockPageViewModel _vm = new();

    public ProtectionLockPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.ProtectionLocks?.Root ?? "(未就绪)") +
            " · list/show/digest/check-change 只读零写；create/release 写 op（fs_write + capability edit + consent + confirm + 非空 reason + 具名人类 by）" +
            " · active 锁在 candidate accept / ai-action apply / projection reproject 等写入前由公共 guard 拦截 → 阻塞零写并给锁 id/原因/路径/fix";
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, "帮助已切换：锁定后要改受保护内容必须先具名 release 并填原因；尝试写入会被公共 guard 阻塞零写并给出锁 id/原因/路径/fix");
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        AutomationProperties.SetName(ErrorText, "错误与修复提示：" + msg);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error ?? ""; return; }
        var status = string.IsNullOrWhiteSpace(FilterStatusBox.Text) ? null : FilterStatusBox.Text.Trim();
        var kind = string.IsNullOrWhiteSpace(FilterKindBox.Text) ? null : FilterKindBox.Text.Trim();
        var path = string.IsNullOrWhiteSpace(FilterPathBox.Text) ? null : FilterPathBox.Text.Trim();
        var r = _svc.ProtectionLocks.Require().List(status, kind, path);
        if (!r.Ok) { ShowError(r); return; }
        var view = ProtectionLockViewParser.Listing(r);
        if (view is null) { ShowError(r); return; }
        ErrorText.Text = "";
        LocksList.Items.Clear();
        _vm.Clear();
        _vm.AcceptList(view);
        foreach (var row in view.Locks) LocksList.Items.Add(ProtectionLockPageText.LockItem(row));
        var sum = ProtectionLockPageText.ListStatus(view);
        StatusText.Text = sum;
        AutomationProperties.SetName(StatusText, sum);
    }

    private void OnLockSelected(object sender, SelectionChangedEventArgs e)
    {
        var id = _vm.IdAt(LocksList.SelectedIndex);
        if (id is not null) IdBox.Text = id;
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error ?? ""; return; }
        var r = _svc.ProtectionLocks.Require().Show(IdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var view = ProtectionLockViewParser.Show(r);
        if (view is null) { ShowError(r); return; }
        ErrorText.Text = "";
        var text = ProtectionLockPageText.Show(view);
        ResultText.Text = text;
        AutomationProperties.SetName(ResultText, "保护锁详情：" + text);
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error ?? ""; return; }
        var target = ProtectionLockPayloads.Target((KindBox.Text ?? "").Trim(), (PathBox.Text ?? "").Trim(), PointerBox.Text ?? "", LineStartBox.Text ?? "", LineEndBox.Text ?? "", CollectionBox.Text ?? "", SelectorIdBox.Text ?? "");
        var r = _svc.ProtectionLocks.Require().Create(target, DigestBox.Text, ByBox.Text ?? "", ByNameBox.Text, RoleBox.Text ?? "", ReasonBox.Text ?? "", ConfirmCheck.IsChecked == true);
        if (!r.Ok) { ShowError(r); return; }
        var view = ProtectionLockViewParser.Created(r);
        if (view is null) { ShowError(r); return; }
        ErrorText.Text = "";
        if (!string.IsNullOrWhiteSpace(view.Record.Id)) IdBox.Text = view.Record.Id;
        var text = ProtectionLockPageText.CreateStatus(view);
        ResultText.Text = text;
        AutomationProperties.SetName(ResultText, "保护锁创建结果：" + text);
    }

    private void OnRelease(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error ?? ""; return; }
        var r = _svc.ProtectionLocks.Require().Release(IdBox.Text ?? "", ReleaseByBox.Text ?? "", ReleaseByNameBox.Text, ReleaseRoleBox.Text ?? "", ReleaseReasonBox.Text ?? "", ConfirmCheck.IsChecked == true);
        if (!r.Ok) { ShowError(r); return; }
        var view = ProtectionLockViewParser.Released(r);
        if (view is null) { ShowError(r); return; }
        ErrorText.Text = "";
        var text = ProtectionLockPageText.ReleaseStatus(view);
        ResultText.Text = text;
        AutomationProperties.SetName(ResultText, "保护锁释放结果（留痕）：" + text);
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ErrorText.Text = _svc.Error ?? ""; return; }
        var changes = ProtectionLockPayloads.Changes((ChangePathBox.Text ?? "").Trim(), BeforeBox.Text ?? "", AfterBox.Text ?? "");
        var r = _svc.ProtectionLocks.Require().CheckChange(changes);
        if (!r.Ok) { ShowError(r); return; }
        var view = ProtectionLockViewParser.Checked(r);
        if (view is null) { ShowError(r); return; }
        ErrorText.Text = "";
        BlockText.Text = ProtectionLockPageText.CheckStatus(view);
        AutomationProperties.SetName(BlockText, "写前检查结果：" + BlockText.Text);
    }
}
