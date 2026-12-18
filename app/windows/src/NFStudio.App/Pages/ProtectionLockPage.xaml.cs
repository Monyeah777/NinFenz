using System;
using System.Collections.Generic;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-61 锁定槽位 / 保护对象 Studio 页（静态面）：经 ProtectionLockService 调同一核心 op：
/// protection-lock-list / show / digest / check-change（只读）与 protection-lock-create / release（写 op：confirm + 非空 reason + 具名人类 by）。
/// 列表显示 id/kind/path/原因/锁定人/状态/stale/释放留痕；release 保留记录与 previous_lock_digests 链；check-change 显示阻塞提示（锁 id/原因/路径/fix）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （WinUI 构建 / UI smoke / 屏幕读屏器未实机跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class ProtectionLockPage : Page
{
    private readonly List<string> _ids = new();

    public ProtectionLockPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; }
        catch { return n.ToJsonString(); }
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.ProtectionLocks?.Root ?? "(未就绪)") +
            " · list/show/digest/check-change 只读零写；create/release 写 op（fs_write + capability edit + consent + confirm + 非空 reason + 具名人类 by）" +
            " · active 锁在 candidate accept / ai-action apply / projection reproject 等写入前由公共 guard 拦截 → 阻塞零写并给锁 id/原因/路径/fix";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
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

    private static JsonObject BuildTarget(string kind, string path, string pointer, string ls, string le, string collection, string selectorId)
    {
        var target = new JsonObject { ["kind"] = kind, ["path"] = path };
        if (kind == "field" && !string.IsNullOrWhiteSpace(pointer)) target["pointer"] = pointer.Trim();
        if (kind == "block")
        {
            if (int.TryParse(ls.Trim(), out var s)) target["line_start"] = s;
            if (int.TryParse(le.Trim(), out var e2)) target["line_end"] = e2;
        }
        if (kind == "slot")
        {
            var sel = new JsonObject();
            if (!string.IsNullOrWhiteSpace(collection)) sel["collection"] = collection.Trim();
            if (!string.IsNullOrWhiteSpace(selectorId)) sel["id"] = selectorId.Trim();
            target["selector"] = sel;
        }
        return target;
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { ErrorText.Text = AppServices.Error ?? ""; return; }
        var status = string.IsNullOrWhiteSpace(FilterStatusBox.Text) ? null : FilterStatusBox.Text.Trim();
        var kind = string.IsNullOrWhiteSpace(FilterKindBox.Text) ? null : FilterKindBox.Text.Trim();
        var path = string.IsNullOrWhiteSpace(FilterPathBox.Text) ? null : FilterPathBox.Text.Trim();
        var r = AppServices.ProtectionLocks!.List(status, kind, path);
        if (!r.Ok) { ShowError(r); return; }
        ErrorText.Text = "";
        var res = r.Result;
        LocksList.Items.Clear();
        _ids.Clear();
        if (res?["locks"] is JsonArray arr)
        {
            foreach (var it in arr)
            {
                if (it is not JsonObject l) continue;
                var t = l["target"] as JsonObject;
                var by = l["locked_by"] as JsonObject;
                var loc = S(t?["kind"]) + " " + S(t?["path"]);
                if (S(t?["kind"]) == "field") loc += " pointer=" + S(t?["pointer"]);
                if (S(t?["kind"]) == "block") loc += " lines=" + S(t?["line_start"]) + "-" + S(t?["line_end"]);
                if (S(t?["kind"]) == "slot") loc += " selector=" + S((t?["selector"] as JsonObject)?["collection"]) + "/" + S((t?["selector"] as JsonObject)?["id"]);
                _ids.Add(S(l["id"]));
                var stale = l["stale"]?.GetValue<bool>() == true ? " · STALE(锁外已改)" : "";
                var rel = S(l["status"]) == "released" ? " · 已释放 by " + S((l["released_by"] as JsonObject)?["name"]) + " 原因:" + S(l["release_reason"]) : "";
                LocksList.Items.Add(S(l["id"]) + " · " + loc + " · " + S(l["status"]) + stale + rel + " · 原因:" + S(l["reason"]) + " · 锁定人:" + S(by?["name"]));
            }
        }
        var invalid = res?["invalid"] as JsonArray;
        var invText = "";
        if (invalid is not null)
        {
            foreach (var iv in invalid) invText += " · INVALID " + S(iv?["path"]) + " " + S(iv?["code"]) + " " + S(iv?["message"]);
        }
        var sum = "保护锁 total=" + S(res?["total"]) + " count=" + S(res?["count"]) + " active=" + S(res?["active_count"]) +
                  " released=" + S(res?["released_count"]) + " invalid=" + S(res?["invalid_count"]) + invText;
        StatusText.Text = sum;
        AutomationProperties.SetName(StatusText, sum);
    }

    private void OnLockSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = LocksList.SelectedIndex;
        if (i >= 0 && i < _ids.Count) IdBox.Text = _ids[i];
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { ErrorText.Text = AppServices.Error ?? ""; return; }
        var r = AppServices.ProtectionLocks!.Show(IdBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        ErrorText.Text = "";
        var res = r.Result;
        var lockObj = res?["lock"] as JsonObject;
        var text = "锁 " + S(lockObj?["id"]) + " status=" + S(lockObj?["status"]) + " stale=" + S(res?["stale"]) +
                   " digest=" + S(lockObj?["digest"]) + " current=" + S(res?["current_digest"]) +
                   " reason=" + S(lockObj?["reason"]) + " locked_by=" + S((lockObj?["locked_by"] as JsonObject)?["name"]) +
                   " released_by=" + S((lockObj?["released_by"] as JsonObject)?["name"]) + " release_reason=" + S(lockObj?["release_reason"]) +
                   " previous_lock_digests=" + S(lockObj?["previous_lock_digests"]?.ToJsonString());
        ResultText.Text = text;
        AutomationProperties.SetName(ResultText, "保护锁详情：" + text);
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { ErrorText.Text = AppServices.Error ?? ""; return; }
        var target = BuildTarget((KindBox.Text ?? "").Trim(), (PathBox.Text ?? "").Trim(), PointerBox.Text ?? "", LineStartBox.Text ?? "", LineEndBox.Text ?? "", CollectionBox.Text ?? "", SelectorIdBox.Text ?? "");
        var r = AppServices.ProtectionLocks!.Create(target, DigestBox.Text, ByBox.Text ?? "", ByNameBox.Text, RoleBox.Text ?? "", ReasonBox.Text ?? "", ConfirmCheck.IsChecked == true);
        if (!r.Ok) { ShowError(r); return; }
        ErrorText.Text = "";
        var res = r.Result;
        var rec = res?["record"] as JsonObject;
        if (rec is not null && !string.IsNullOrWhiteSpace(S(rec["id"]))) IdBox.Text = S(rec["id"]);
        var text = "create lock_id=" + S(res?["lock_id"]) + " already=" + S(res?["already"]) + " changed=" + S(res?["changed"]) + " record_path=" + S(res?["record_path"]) + " lock_digest=" + S(res?["lock_digest"]);
        ResultText.Text = text;
        AutomationProperties.SetName(ResultText, "保护锁创建结果：" + text);
    }

    private void OnRelease(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { ErrorText.Text = AppServices.Error ?? ""; return; }
        var r = AppServices.ProtectionLocks!.Release(IdBox.Text ?? "", ReleaseByBox.Text ?? "", ReleaseByNameBox.Text, ReleaseRoleBox.Text ?? "", ReleaseReasonBox.Text ?? "", ConfirmCheck.IsChecked == true);
        if (!r.Ok) { ShowError(r); return; }
        ErrorText.Text = "";
        var res = r.Result;
        var rec = res?["record"] as JsonObject;
        var text = "release lock_id=" + S(res?["lock_id"]) + " already=" + S(res?["already"]) + " changed=" + S(res?["changed"]) +
                   " released_by=" + S((rec?["released_by"] as JsonObject)?["name"]) + " released_at=" + S(rec?["released_at"]) +
                   " release_reason=" + S(rec?["release_reason"]) + " previous_lock_digests=" + S(rec?["previous_lock_digests"]?.ToJsonString()) +
                   " 记录保留:" + S(res?["record_path"]);
        ResultText.Text = text;
        AutomationProperties.SetName(ResultText, "保护锁释放结果（留痕）：" + text);
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { ErrorText.Text = AppServices.Error ?? ""; return; }
        var change = new JsonObject { ["path"] = (ChangePathBox.Text ?? "").Trim(), ["before"] = BeforeBox.Text ?? "", ["after"] = AfterBox.Text ?? "" };
        var changes = new JsonArray { change };
        var r = AppServices.ProtectionLocks!.CheckChange(changes);
        if (!r.Ok) { ShowError(r); return; }
        ErrorText.Text = "";
        var res = r.Result;
        var blocked = res?["blocked"]?.GetValue<bool>() == true;
        var text = "";
        if (res?["violations"] is JsonArray arr)
        {
            foreach (var v in arr)
            {
                text += "[BLOCKED " + S(v?["code"]) + "] 锁 " + S(v?["lock_id"]) + " · 原因:" + S(v?["reason"]) + " · 路径:" + S(v?["path"]) + " · 修复:" + S(v?["fix"]) + "\n";
            }
        }
        var verdict = (blocked ? "blocked" : "allow") + " · decision=" + S(res?["decision"]) + " · changes_checked=" + S(res?["changes_checked"]) + " · active_locks=" + S(res?["active_locks"]);
        BlockText.Text = text.Length == 0 ? verdict : text + verdict;
        AutomationProperties.SetName(BlockText, "写前检查结果：" + BlockText.Text);
    }
}
