using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-20 离线包源 Studio 页：本地 folder / zip / 已装区只读源视图 → 包详情/文件/来源/签名/版本 →
/// 验签复核 → 显式确认安装/升级/卸载（旧版本保留、旧单旧锁不变）→ 已装列表/可用升级/依赖提示/审计。
/// 全程离线；签名状态用文字（verified/unknown/invalid/revoked，不只颜色/不只靠颜色）；所有控件 AutomationProperties.Name、
/// 键盘可达（Enter 看详情、Tab 走按钮）、状态 LiveSetting 可读屏；与 CLI/MCP 同一核心 op、同 digest/records。
/// UI smoke / WinUI 构建实跑与否如实登记方案 §10。
/// </summary>
public sealed partial class PackageSourcePage : Page
{
    private static readonly string[] SourceOps = { "package-source-list", "package-source-show" };

    public PackageSourcePage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string ShortDigest(string v) => v.Length > 16 ? v.Substring(0, 16) + "…" : v;

    private static string Err(CoreResponse r) =>
        (r.Error?.Code ?? "") + " · " + (r.Error?.Message ?? "") + " · 修复指引：" + (r.Error?.Fix ?? "");

    private static string Sig(JsonObject? sig)
    {
        if (sig is null) return "signature=unknown";
        return "signature=" + S(sig["status"]) + " signer=" + S(sig["signer"]) + " fingerprint=" + ShortDigest(S(sig["fingerprint"])) +
            " trust_root_digest=" + ShortDigest(S(sig["trust_root_digest"])) + (S(sig["reason"]).Length > 0 ? " reason=" + S(sig["reason"]) : "");
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.PackageSources?.Root ?? "(未就绪)") +
            " · 以下全部只读本地源（folder/zip/installed）；不访问网络、不调用 URL。";
        LinksText.Text = "互操作：安装 kind=domain-pack 后派生视图 packages/local_repo 可被 nf combine workbench catalog --repo 消费；" +
            "V6-16 旧锁不变，换锁需显式 nf lock change；V6-17 已装域包只读列出（签名 unknown，不冒充 verified）；" +
            "V6-19 nf refs who-uses 可查引用/谁用。";
        AvailableText.Text = "可用升级只提示不自动安装：点「列已装」前先填本地源路径；升级需选中行 + 勾选确认 + 点「升级」。";
        if (AppServices.PackageSources is null)
        {
            StatusText.Text = "离线包源服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        StatusText.Text = "离线包源就绪：先填本地源路径（或填 installed）→ 列源 / 列已装。只读操作不写盘；安装/升级/卸载必须勾选确认。";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private bool Ready()
    {
        if (AppServices.PackageSources is null)
        {
            ErrorText.Text = "离线包源服务未就绪";
            return false;
        }
        ErrorText.Text = "";
        return true;
    }

    private string SourceArg()
    {
        var s = (SourceBox.Text ?? "").Trim();
        return s.Length == 0 ? "installed" : s;
    }

    private void FillIdVersion(string line)
    {
        var head = (line ?? "").Split(' ')[0];
        var at = head.LastIndexOf('@');
        if (at > 0)
        {
            IdBox.Text = head.Substring(0, at);
            VersionBox.Text = head.Substring(at + 1);
        }
    }

    private void OnSourceSelected(object sender, SelectionChangedEventArgs e)
    {
        if (SourceList.SelectedItem is string line) FillIdVersion(line);
    }

    private void OnInstalledSelected(object sender, SelectionChangedEventArgs e)
    {
        if (InstalledList.SelectedItem is string line) FillIdVersion(line);
    }

    private void OnUpgradeSelected(object sender, SelectionChangedEventArgs e)
    {
        if (UpgradesList.SelectedItem is string line)
        {
            // 行格式："↑ id from → to ..."：取 id 填入 IdBox，VersionBox 填 to 目标版本
            var parts = (line ?? "").Split(' ');
            if (parts.Length >= 4)
            {
                IdBox.Text = parts[1];
                VersionBox.Text = parts[3];
            }
        }
    }

    private void OnSourceKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { OnShow(sender, new RoutedEventArgs()); }
    }

    private void OnInstalledKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter)
        {
            if (InstalledList.SelectedItem is string line) FillIdVersion(line);
            OnShow(sender, new RoutedEventArgs());
        }
    }

    private void OnListSource(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var svc = AppServices.PackageSources!;
        var res = svc.SourceList(SourceArg(), TrustBox.Text);
        SourceList.Items.Clear();
        if (res.Result is not JsonObject view)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "列源失败：" + Err(res);
            return;
        }
        var src = view["source"] as JsonObject ?? new JsonObject();
        StatusText.Text = "源 [" + S(src["kind"]) + "] " + S(src["location"]) + " · packages=" +
            ((view["packages"] as JsonArray)?.Count ?? 0) + " · invalid=" + ((view["invalid"] as JsonArray)?.Count ?? 0) +
            " · source_digest=" + S(view["source_digest"]);
        foreach (var p in view["packages"] as JsonArray ?? new JsonArray())
        {
            if (p is not JsonObject po) continue;
            SourceList.Items.Add(S(po["id"]) + "@" + S(po["version"]) + " [" + S(po["kind"]) + "] digest=" + ShortDigest(S(po["digest"])) +
                " src=" + S(po["source_path"]) + " " + Sig(po["signature"] as JsonObject) + " valid=" + S(po["valid"]) +
                " installable=" + S(po["installable"]));
        }
        foreach (var inv in view["invalid"] as JsonArray ?? new JsonArray())
        {
            if (inv is JsonObject io)
                SourceList.Items.Add("! " + S(io["source_path"]) + ": " + S(io["message"]));
        }
    }

    private void OnListInstalled(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var svc = AppServices.PackageSources!;
        var src = (SourceBox.Text ?? "").Trim();
        var res = svc.Installed(src.Length > 0 ? src : null, TrustBox.Text);
        InstalledList.Items.Clear();
        UpgradesList.Items.Clear();
        if (res.Result is not JsonObject view)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "列已装失败：" + Err(res);
            return;
        }
        StatusText.Text = "已装包 count=" + ((view["installed"] as JsonArray)?.Count ?? 0) +
            " · 可用升级=" + ((view["upgrades"] as JsonArray)?.Count ?? 0) + " · 旧单与旧锁不变；新版本只在新装/显式换锁后使用（nf lock change）";
        var lines = new List<string>();
        foreach (var i in view["installed"] as JsonArray ?? new JsonArray())
        {
            if (i is not JsonObject io) continue;
            InsertInstalled(io, view);
            lines.Add(S(io["id"]) + "@" + S(io["version"]) + " state=" + S(io["state"]) + " origin=" + S(io["origin"]) +
                " managed=" + S(io["managed"]) + " install_id=" + S(io["install_id"]) + " digest=" + ShortDigest(S(io["digest"])) +
                " " + Sig(io["signature"] as JsonObject) + " path=" + S(io["path"]));
        }
        var upCount = 0;
        foreach (var u in view["upgrades"] as JsonArray ?? new JsonArray())
        {
            if (u is not JsonObject uo) continue;
            upCount++;
            UpgradesList.Items.Add("↑ " + S(uo["id"]) + " " + S(uo["from_version"]) + " → " + S(uo["to_version"]) +
                " release=" + S(uo["release_version"]) + " digest=" + ShortDigest(S(uo["to_digest"])) +
                " installable=" + S(uo["installable"]) + " signature=" + S(uo["signature_status"]));
        }
        AvailableText.Text = upCount == 0
            ? "可用升级：0（没有更高版本候选；只提示，不自动安装）"
            : "可用升级：" + upCount + " 条（只提示不自动安装：选中一行 → 填好本地源 + 勾选确认 → 点「升级」；旧版本保留）";
        // 列表项是文字行；单独保存可读详情在下方（选中/看详情）。
        DetailText.Text = string.Join("\n", lines);
    }

    private void InsertInstalled(JsonObject io, JsonObject view)
    {
        var main = io.DeepClone().AsObject();
        if (!main.ContainsKey("source_digest"))
        {
            var src = main["source"] as JsonObject;
            main["source_digest"] = src?["digest"]?.DeepClone() ?? JsonValue.Create("");
        }
        _ = view;
        _ = main;
        // 列表文本在 OnListInstalled 拼接；此方法保留为兼容入口，无副作用。
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "请先选一行或填包 id"; return; }
        var svc = AppServices.PackageSources!;
        var src = (SourceBox.Text ?? "").Trim();
        CoreResponse res;
        if (src.Length > 0 && SourceList.SelectedItem is string)
            res = svc.SourceShow(src, id, VersionBox.Text, TrustBox.Text);
        else
            res = svc.Show(id, VersionBox.Text, TrustBox.Text);
        if (res.Result is not JsonObject d)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "看详情失败：" + Err(res);
            return;
        }
        if (!(d["found"] as JsonValue)?.TryGetValue<bool>(out var found) == true || !found)
        {
            DetailText.Text = "未找到包（" + S(d["context"]) + "）。用「列源」或「列已装」查看可用 id/version。";
            SignatureText.Text = "signature=unknown（未找到）";
            StatusText.Text = "未找到包";
            return;
        }
        var pkg = d["package"] as JsonObject ?? new JsonObject();
        var source = d["source"] as JsonObject ?? new JsonObject();
        var lines = new List<string>
        {
            S(pkg["id"]) + "@" + S(pkg["version"]) + " [" + S(pkg["kind"]) + "] release=" + S(pkg["release_version"]),
            "digest=" + S(pkg["digest"]) + " tree_digest=" + S(pkg["tree_digest"]),
            "title=" + S(pkg["title"]) + " license=" + S(pkg["license"]) + " created_at=" + S(pkg["created_at"]),
            "source=" + S(source["kind"]) + " location=" + S(source["location"]) + " source_digest=" + S(source["digest"]) + " source_path=" + S(d["source_path"]),
            "valid=" + S(d["valid"]) + " installable=" + S(d["installable"]) + " installed_versions=" + (d["installed_versions"]?.ToJsonString() ?? "[]") + " upgrade_available=" + S(d["upgrade_available"]),
        };
        foreach (var f in d["files"] as JsonArray ?? new JsonArray())
        {
            if (f is JsonObject fo) lines.Add("  · " + S(fo["path"]) + "  " + S(fo["sha256"]) + "  " + S(fo["size"]) + " bytes");
        }
        foreach (var it in d["issues"] as JsonArray ?? new JsonArray())
        {
            if (it is JsonObject ito) lines.Add("  ! " + S(ito["code"]) + " " + S(ito["path"]) + ": " + S(ito["message"]) + " → " + S(ito["fix"]));
        }
        var rec = d["record"] as JsonObject;
        if (rec is not null)
        {
            var inst = rec["installed"] as JsonObject ?? new JsonObject();
            lines.Add("record: id=" + S(rec["id"]) + " state=" + S(inst["state"]) + " install_digest=" + S(rec["install_digest"]) +
                " installed_at=" + S(inst["at"]) + " by=" + S(inst["by"]) + " path=" + S(inst["path"]));
        }
        DetailText.Text = string.Join("\n", lines);
        SignatureText.Text = "签名（文字状态）：" + Sig(d["signature"] as JsonObject) +
            " · valid=" + S(d["valid"]) + " installable=" + S(d["installable"]) +
            " · 来源可见：source.kind=" + S(source["kind"]) + " digest=" + S(source["digest"]);
        StatusText.Text = "详情（只读）：" + S(pkg["id"]) + "@" + S(pkg["version"]) + " context=" + S(d["context"]);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "请先选一行或填包 id"; return; }
        var svc = AppServices.PackageSources!;
        var src = (SourceBox.Text ?? "").Trim();
        var res = svc.Verify(id, VersionBox.Text, src.Length > 0 && SourceList.SelectedItem is string ? src : null, TrustBox.Text);
        if (res.Result is not JsonObject v)
        {
            ErrorText.Text = Err(res);
            VerifyResultText.Text = "验签失败：" + Err(res);
            return;
        }
        var ch = v["checks"] as JsonObject ?? new JsonObject();
        VerifyResultText.Text = "验签复核 target=" + S(v["target"]) + " verdict=" + S(v["verdict"]) + " ok=" + S(v["ok"]) +
            " checks: manifest=" + S(ch["manifest"]) + " files=" + S(ch["files"]) + " tree=" + S(ch["tree"]) +
            " record=" + S(ch["record"]) + " signature=" + S(ch["signature"]) +
            " · " + Sig(v["signature"] as JsonObject) + " · digest=" + S(v["digest"]);
        var bad = "";
        foreach (var it in v["issues"] as JsonArray ?? new JsonArray())
        {
            if (it is JsonObject ito) bad += "\n! " + S(ito["code"]) + " " + S(ito["path"]) + ": " + S(ito["message"]) + " → " + S(ito["fix"]);
        }
        if (bad.Length > 0) VerifyResultText.Text += bad;
        StatusText.Text = "验签完成：" + S(v["verdict"]);
    }

    private void ApplyOperation(CoreResponse res)
    {
        if (res.Result is not JsonObject o)
        {
            ErrorText.Text = Err(res);
            OperationResultText.Text = "操作失败：" + Err(res);
            StatusText.Text = "写操作失败（未留半成品）：" + Err(res);
            return;
        }
        var rec = o["record"] as JsonObject;
        var inst = rec?["installed"] as JsonObject;
        var adv = o["lock_advisory"] as JsonObject;
        var parts = new List<string>
        {
            "action=" + S(o["action"]) + " ok=" + S(o["ok"]) + " id=" + S(o["id"]) + " version=" + S(o["version"]) +
            " from_version=" + S(o["from_version"]) + " already=" + S(o["already"]),
            "lock_advisory: changed=" + S(adv?["changed"]) + " · " + S(adv?["message"]),
        };
        if (rec is not null) parts.Add("record: id=" + S(rec["id"]) + " state=" + S(inst?["state"]) + " path=" + S(inst?["path"]) + " install_digest=" + S(rec["install_digest"]));
        var rem = o["removed"] as JsonObject;
        if (rem is not null) parts.Add("removed: install_id=" + S(rem["install_id"]) + " path=" + S(rem["path"]) + " record_path=" + S(rem["record_path"]));
        if (o["local_repo"] is JsonValue lr && lr.TryGetValue<string>(out var lrv)) parts.Add("local_repo=" + lrv);
        foreach (var w in o["warnings"] as JsonArray ?? new JsonArray())
        {
            if (w is JsonObject wo) parts.Add("warn " + S(wo["code"]) + ": " + S(wo["message"]) + " → " + S(wo["fix"]));
        }
        var deps = new List<string>();
        foreach (var d in o["dependents"] as JsonArray ?? new JsonArray())
        {
            if (d is JsonObject dobj) deps.Add(S(dobj["id"]) + "@" + S(dobj["version"]));
        }
        DependentsText.Text = deps.Count == 0 ? "依赖者：无" : "依赖者（未删/未回滚）：" + string.Join(", ", deps);
        var audit = o["audit"] as JsonObject;
        if (audit is not null) parts.Add("audit event_digest=" + S(audit["event_digest"]) + " at=" + S(audit["at"]) + " by=" + S(audit["by"]));
        OperationResultText.Text = string.Join("\n", parts);
        StatusText.Text = "写操作完成：" + S(o["action"]) + " " + S(o["id"]) + "@" + S(o["version"]) + "（只写本地安装库；源与其它已装包未动，旧单旧锁不变）";
        OnListInstalled(this, new RoutedEventArgs());
    }

    private bool ConfirmOk()
    {
        if (ConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = "写操作需显式确认：请勾选「我确认执行安装 / 升级 / 卸载」后再点（无确认零副作用，NF-PKG-010）";
            StatusText.Text = "未确认：没有写入任何内容";
            return false;
        }
        return true;
    }

    private void OnInstall(object sender, RoutedEventArgs e)
    {
        if (!Ready() || !ConfirmOk()) return;
        var svc = AppServices.PackageSources!;
        var res = svc.Install(SourceArg(), (IdBox.Text ?? "").Trim(), VersionBox.Text, TrustBox.Text, true);
        ApplyOperation(res);
    }

    private void OnUpgrade(object sender, RoutedEventArgs e)
    {
        if (!Ready() || !ConfirmOk()) return;
        var svc = AppServices.PackageSources!;
        var res = svc.Upgrade((IdBox.Text ?? "").Trim(), SourceArg(), VersionBox.Text, TrustBox.Text, true);
        ApplyOperation(res);
    }

    private void OnUninstall(object sender, RoutedEventArgs e)
    {
        if (!Ready() || !ConfirmOk()) return;
        var svc = AppServices.PackageSources!;
        var res = svc.Uninstall((IdBox.Text ?? "").Trim(), VersionBox.Text, true, AckDependentsCheck.IsChecked == true);
        ApplyOperation(res);
    }

    private void OnAudit(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var svc = AppServices.PackageSources!;
        var res = svc.Audit();
        AuditList.Items.Clear();
        if (res.Result is not JsonObject a)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "审计失败：" + Err(res);
            return;
        }
        StatusText.Text = "审计事件 count=" + S(a["count"]) + "（每条 event_digest 可复算：源路径/摘要/签名者/前后状态/by/at）";
        foreach (var ev in a["events"] as JsonArray ?? new JsonArray())
        {
            if (ev is not JsonObject eo) continue;
            var pkg = eo["package"] as JsonObject ?? new JsonObject();
            AuditList.Items.Add(S(eo["action"]) + " " + S(eo["install_id"]) + " " + S(pkg["id"]) + "@" + S(pkg["version"]) +
                " digest=" + ShortDigest(S(pkg["digest"])) + " " + Sig(eo["signature"] as JsonObject) +
                " at=" + S(eo["at"]) + " by=" + S(eo["by"]) + " event_digest=" + S(eo["event_digest"]));
        }
    }
}
