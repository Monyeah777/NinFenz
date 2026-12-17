using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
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
/// </summary>
public sealed partial class InputLockPage : Page
{
    private JsonObject? _lock;

    public InputLockPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static bool B(JsonNode? n) => n is JsonValue v && v.TryGetValue<bool>(out var b) && b;

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    private static void AddLines(ListView list, IEnumerable<string> lines)
    {
        list.Items.Clear();
        foreach (var line in lines) list.Items.Add(line);
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.InputLocks?.Root ?? "(未就绪)") +
            " · input-lock build 读取 order.inputs 对应真实文件（相对 root）；不自动填 digest；保存写入 input-locks/<order>/";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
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
        _lock = null;
        ErrorText.Text = "";
        LockDigestText.Text = "";
        VerifyResultText.Text = "";
        DiffSummaryText.Text = "";
        EntriesList.Items.Clear();
        DiffList.Items.Clear();
    }

    private void ShowLock(JsonObject o)
    {
        _lock = o;
        var sm = o["summary"] as JsonObject;
        LockDigestText.Text =
            "输入指纹锁 " + S(o["id"]) + " · lock_digest=" + S(o["lock_digest"]) +
            " · order=" + S(o["order_ref"]) + "@r" + S(o["order_revision"]) +
            " · inputs=" + S(sm?["inputs"]) + " with_digest=" + S(sm?["with_digest"]) + " bytes_total=" + S(sm?["bytes_total"]);
        var lines = new List<string>();
        if (o["entries"] is JsonArray arr)
        {
            foreach (var node in arr)
            {
                if (node is not JsonObject e) continue;
                var line = "[" + S(e["kind"]) + "] slot=" + S(e["slot"]) + " uri=" + S(e["uri"]) +
                           " digest=" + S(e["digest"]) + " bytes=" + S(e["bytes"]) + " source=" + S(e["source"]);
                if (!string.IsNullOrEmpty(S(e["dataset_digest"]))) line += " dataset_digest=" + S(e["dataset_digest"]);
                lines.Add(line);
            }
        }
        AddLines(EntriesList, lines);
        if (lines.Count == 0) EntriesList.Items.Add("（空输入清单：inputs=0；空锁合法但没有任何输入）");
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (AppServices.InputLocks is null) { ErrorText.Text = "输入指纹锁服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearDisplay();
        var oid = (OrderIdBox.Text ?? "").Trim();
        if (oid.Length == 0) { ErrorText.Text = "[NF-FPR-014] 需要生产单 id（po_...）；修复：先在订单页建单并绑定真实输入"; StatusText.Text = "未构建：缺订单 id"; return; }
        var res = AppServices.InputLocks.Build(oid);
        if (res.Result is not JsonObject o)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "构建失败（缺 digest / 内容不符 / 文件缺失等直接失败，不自动填 digest）";
            return;
        }
        ShowLock(o);
        StatusText.Text = "已构建输入指纹锁（只读）：每槽位实际内容复算 digest；可复核或比较";
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.InputLocks is null) { ErrorText.Text = "输入指纹锁服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearDisplay();
        var oid = (OrderIdBox.Text ?? "").Trim();
        if (oid.Length == 0) { ErrorText.Text = "[NF-FPR-014] 需要生产单 id 才能显示已保存/最新 run 的锁"; StatusText.Text = "未显示：缺订单 id"; return; }
        var res = AppServices.InputLocks.Show(oid);
        if (res.Result is not JsonObject o)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "没有可显示的已保存输入指纹锁（NF-FPR-023）";
            return;
        }
        ShowLock(o);
        StatusText.Text = "已显示已保存 head / 最新 run 的输入指纹锁（只读）";
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (AppServices.InputLocks is null) { ErrorText.Text = "输入指纹锁服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (_lock is null) { ErrorText.Text = "[NF-FPR-016] 先构建或显示出输入指纹锁再保存"; StatusText.Text = "未保存：没有当前锁"; return; }
        var confirm = SaveConfirmCheck.IsChecked == true;
        var reason = (SaveReasonBox.Text ?? "").Trim();
        var res = AppServices.InputLocks.Save(_lock, confirm, reason);
        if (res.Result is JsonObject saved)
        {
            ErrorText.Text = "";
            StatusText.Text = "已保存输入指纹锁：lock_path=" + S(saved["lock_path"]) + " head=" + S(saved["head_path"]) +
                              " already=" + S(saved["already"]) + " by=" + S(saved["by"]) + " reason=" + S(saved["reason"]);
            return;
        }
        ErrorText.Text = Err(res);
        StatusText.Text = "保存被拒绝或失败（缺 confirm → NF-FPR-030；空 reason → NF-FPR-031；不写盘）";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.InputLocks is null) { ErrorText.Text = "输入指纹锁服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (_lock is null) { ErrorText.Text = "[NF-FPR-016] 先构建或显示出输入指纹锁再复核"; StatusText.Text = "未复核：没有当前锁"; return; }
        var res = AppServices.InputLocks.Verify(_lock);
        if (res.Result is not JsonObject rep)
        {
            VerifyResultText.Text = Err(res);
            StatusText.Text = "复核失败（核心直接报错）";
            return;
        }
        var ok = B(rep["ok"]);
        var lines = new List<string>
        {
            "ok=" + S(rep["ok"]) + " verdict=" + S(rep["verdict"]) + " schema_ok=" + S(rep["schema_ok"]) +
            " normalized=" + S(rep["normalized"]) + " digest_match=" + S(rep["digest_match"]) + " id_match=" + S(rep["id_match"]) +
            " content_checked=" + S(rep["content_checked"]) + " entries_checked=" + S(rep["entries_checked"]),
            "lock_digest=" + S(rep["lock_digest"]) + " computed_digest=" + S(rep["computed_digest"]),
        };
        if (rep["issues"] is JsonArray issues)
        {
            foreach (var node in issues)
            {
                if (node is not JsonObject i) continue;
                lines.Add("[" + S(i["severity"]) + "] " + S(i["code"]) + " " + S(i["path"]) + " · " + S(i["message"]) + " · 修复：" + S(i["fix"]));
            }
        }
        VerifyResultText.Text = string.Join("\n", lines);
        if (ok) { ErrorText.Text = ""; StatusText.Text = "输入指纹锁复核通过（ok=true；给 root 时已逐条现场重算实际内容）"; }
        else { ErrorText.Text = "[NF-FPR-020] 输入指纹锁复核失败/被改：看 issues 的 code/path/message/fix；不得把失败当通过"; StatusText.Text = "输入指纹锁复核失败（被改/过期/内容不符）"; }
    }

    private static JsonObject? LoadLockFile(string path)
    {
        var p = path.Trim();
        if (p.Length == 0) return null;
        if (Directory.Exists(p)) p = Path.Combine(p, "input-lock.json");
        if (!File.Exists(p)) return null;
        return JsonNode.Parse(File.ReadAllText(p)) as JsonObject;
    }

    private void OnDiff(object sender, RoutedEventArgs e)
    {
        if (AppServices.InputLocks is null) { ErrorText.Text = "输入指纹锁服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        DiffList.Items.Clear();
        DiffSummaryText.Text = "";
        JsonObject? fromLock, toLock;
        try
        {
            fromLock = LoadLockFile(FromPathBox.Text ?? "");
            toLock = LoadLockFile(ToPathBox.Text ?? "");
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
        var res = AppServices.InputLocks.Diff(fromLock, toLock);
        if (res.Result is not JsonObject diff)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "diff 失败（坏锁/被改锁不能拿来比较）";
            return;
        }
        var sm = diff["summary"] as JsonObject;
        DiffSummaryText.Text = "summary total=" + S(sm?["total"]) + " added=" + S(sm?["added"]) + " removed=" + S(sm?["removed"]) +
                               " changed=" + S(sm?["changed"]) + " equal=" + S(sm?["equal"]) + " · diff_digest=" + S(diff["diff_digest"]);
        var lines = new List<string>();
        if (diff["changes"] is JsonArray changes)
        {
            foreach (var node in changes)
            {
                if (node is not JsonObject c) continue;
                var st = (S(c["state"]) ?? "").ToUpperInvariant();
                var line = "[" + st + "] slot=" + S(c["slot"]) +
                           " old_digest=" + S(c["old_digest"]) + " (" + S(c["old_bytes"]) + "B) → new_digest=" + S(c["new_digest"]) + " (" + S(c["new_bytes"]) + "B)";
                if (st == "CHANGED") line += " changed_fields=" + (c["changed_fields"] is JsonArray cf ? cf.ToJsonString() : "");
                lines.Add(line);
            }
        }
        AddLines(DiffList, lines);
        if (lines.Count == 0) DiffList.Items.Add("（两份锁都是空输入清单）");
        StatusText.Text = "已比较两份输入指纹锁（按 slot 主键；old/new 完整 entry 与 digest/bytes）";
    }
}
