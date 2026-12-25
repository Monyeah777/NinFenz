using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.PackageSource;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-20 离线包源 Studio 页：本地 folder / zip / 已装区只读源视图 → 包详情/文件/来源/签名/版本 →
/// 验签复核 → 显式确认安装/升级/卸载（旧版本保留、旧单旧锁不变）→ 已装列表/可用升级/依赖提示/审计。
/// 全程离线；签名状态用文字（verified/unknown/invalid/revoked，不只颜色/不只靠颜色）；所有控件 AutomationProperties.Name、
/// 键盘可达（Enter 看详情、Tab 走按钮）、状态 LiveSetting 可读屏；与 CLI/MCP 同一核心 op、同 digest/records。
/// A-02：读/展示/操作路径全部经 Domain/PackageSource 的 typed view model；页面不碰 JSON 节点。
/// UI smoke / WinUI 构建实跑与否如实登记方案 §10。
/// </summary>
public sealed partial class PackageSourcePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private static readonly string[] SourceOps = { "package-source-list", "package-source-show" };

    public PackageSourcePage()
    {
        InitializeComponent();
    }


    private static string ShortDigest(string v) => v.Length > 16 ? v.Substring(0, 16) + "…" : v;


    private static string Sig(PackageSourceSignature? sig)
    {
        if (sig is null) return "signature=unknown";
        return "signature=" + sig.Status + " signer=" + sig.Signer + " fingerprint=" + ShortDigest(sig.Fingerprint) +
            " trust_root_digest=" + ShortDigest(sig.TrustRootDigest) + (sig.Reason.Length > 0 ? " reason=" + sig.Reason : "");
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.PackageSources?.Root ?? "(未就绪)") +
            " · 以下全部只读本地源（folder/zip/installed）；不访问网络、不调用 URL。";
        LinksText.Text = "互操作：安装 kind=domain-pack 后派生视图 packages/local_repo 可被 nf combine workbench catalog --repo 消费；" +
            "V6-16 旧锁不变，换锁需显式 nf lock change；V6-17 已装域包只读列出（签名 unknown，不冒充 verified）；" +
            "V6-19 nf refs who-uses 可查引用/谁用。";
        AvailableText.Text = "可用升级只提示不自动安装：点「列已装」前先填本地源路径；升级需选中行 + 勾选确认 + 点「升级」。";
        if (_svc.PackageSources is null)
        {
            StatusText.Text = "离线包源服务未就绪：" + (_svc.Error ?? "请稍后重试");
            return;
        }
        StatusText.Text = "离线包源就绪：先填本地源路径（或填 installed）→ 列源 / 列已装。只读操作不写盘；安装/升级/卸载必须勾选确认。";
    }


    private bool Ready()
    {
        if (_svc.PackageSources is null)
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
        var svc = _svc.PackageSources!;
        var call = new PackageSourcePageViewModel(svc).SourceList(SourceArg(), TrustBox.Text);
        SourceList.Items.Clear();
        if (call.Value is not { } view)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "列源失败：" + Err(call.Response);
            return;
        }
        var src = view.Source;
        StatusText.Text = "源 [" + src.Kind + "] " + src.Location + " · packages=" +
            view.PackagesCount + " · invalid=" + view.InvalidCount +
            " · source_digest=" + view.SourceDigest;
        foreach (var p in view.Packages)
        {
            SourceList.Items.Add(p.Id + "@" + p.Version + " [" + p.Kind + "] digest=" + ShortDigest(p.Digest) +
                " src=" + p.SourcePath + " " + Sig(p.Signature) + " valid=" + p.Valid +
                " installable=" + p.Installable);
        }
        foreach (var inv in view.Invalid)
        {
            SourceList.Items.Add("! " + inv.SourcePath + ": " + inv.Message);
        }
    }

    private void OnListInstalled(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var svc = _svc.PackageSources!;
        var src = (SourceBox.Text ?? "").Trim();
        var call = new PackageSourcePageViewModel(svc).Installed(src.Length > 0 ? src : null, TrustBox.Text);
        InstalledList.Items.Clear();
        UpgradesList.Items.Clear();
        if (call.Value is not { } view)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "列已装失败：" + Err(call.Response);
            return;
        }
        StatusText.Text = "已装包 count=" + view.InstalledCount +
            " · 可用升级=" + view.UpgradesCount + " · 旧单与旧锁不变；新版本只在新装/显式换锁后使用（nf lock change）";
        var lines = new List<string>();
        foreach (var io in view.Installed)
        {
            lines.Add(io.Id + "@" + io.Version + " state=" + io.State + " origin=" + io.Origin +
                " managed=" + io.Managed + " install_id=" + io.InstallId + " digest=" + ShortDigest(io.Digest) +
                " " + Sig(io.Signature) + " path=" + io.Path);
        }
        var upCount = 0;
        foreach (var uo in view.Upgrades)
        {
            upCount++;
            UpgradesList.Items.Add("↑ " + uo.Id + " " + uo.FromVersion + " → " + uo.ToVersion +
                " release=" + uo.ReleaseVersion + " digest=" + ShortDigest(uo.ToDigest) +
                " installable=" + uo.Installable + " signature=" + uo.SignatureStatus);
        }
        AvailableText.Text = upCount == 0
            ? "可用升级：0（没有更高版本候选；只提示，不自动安装）"
            : "可用升级：" + upCount + " 条（只提示不自动安装：选中一行 → 填好本地源 + 勾选确认 → 点「升级」；旧版本保留）";
        // 列表项是文字行；单独保存可读详情在下方（选中/看详情）。
        DetailText.Text = string.Join("\n", lines);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "请先选一行或填包 id"; return; }
        var svc = _svc.PackageSources!;
        var src = (SourceBox.Text ?? "").Trim();
        var vm = new PackageSourcePageViewModel(svc);
        PackageSourceCall<PackageSourceDetailView> call;
        if (src.Length > 0 && SourceList.SelectedItem is string)
            call = vm.SourceShow(src, id, VersionBox.Text, TrustBox.Text);
        else
            call = vm.Show(id, VersionBox.Text, TrustBox.Text);
        if (call.Value is not { } d)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "看详情失败：" + Err(call.Response);
            return;
        }
        if (!d.Found)
        {
            DetailText.Text = "未找到包（" + d.Context + "）。用「列源」或「列已装」查看可用 id/version。";
            SignatureText.Text = "signature=unknown（未找到）";
            StatusText.Text = "未找到包";
            return;
        }
        var pkg = d.Package;
        var source = d.Source;
        var lines = new List<string>
        {
            pkg.Id + "@" + pkg.Version + " [" + pkg.Kind + "] release=" + pkg.ReleaseVersion,
            "digest=" + pkg.Digest + " tree_digest=" + pkg.TreeDigest,
            "title=" + pkg.Title + " license=" + pkg.License + " created_at=" + pkg.CreatedAt,
            "source=" + source.Kind + " location=" + source.Location + " source_digest=" + source.Digest + " source_path=" + d.SourcePath,
            "valid=" + d.Valid + " installable=" + d.Installable + " installed_versions=" + d.InstalledVersionsJson + " upgrade_available=" + d.UpgradeAvailable,
        };
        foreach (var f in d.Files) lines.Add("  · " + f.Path + "  " + f.Sha256 + "  " + f.Size + " bytes");
        foreach (var it in d.Issues) lines.Add("  ! " + it.Code + " " + it.Path + ": " + it.Message + " → " + it.Fix);
        if (d.Record is { } rec)
        {
            lines.Add("record: id=" + rec.Id + " state=" + rec.State + " install_digest=" + rec.InstallDigest +
                " installed_at=" + rec.InstalledAt + " by=" + rec.By + " path=" + rec.Path);
        }
        DetailText.Text = string.Join("\n", lines);
        SignatureText.Text = "签名（文字状态）：" + Sig(d.Signature) +
            " · valid=" + d.Valid + " installable=" + d.Installable +
            " · 来源可见：source.kind=" + source.Kind + " digest=" + source.Digest;
        StatusText.Text = "详情（只读）：" + pkg.Id + "@" + pkg.Version + " context=" + d.Context;
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "请先选一行或填包 id"; return; }
        var svc = _svc.PackageSources!;
        var src = (SourceBox.Text ?? "").Trim();
        var call = new PackageSourcePageViewModel(svc).Verify(id, VersionBox.Text, src.Length > 0 && SourceList.SelectedItem is string ? src : null, TrustBox.Text);
        if (call.Value is not { } v)
        {
            ErrorText.Text = Err(call.Response);
            VerifyResultText.Text = "验签失败：" + Err(call.Response);
            return;
        }
        var ch = v.Checks;
        VerifyResultText.Text = "验签复核 target=" + v.Target + " verdict=" + v.Verdict + " ok=" + v.Ok +
            " checks: manifest=" + ch.Manifest + " files=" + ch.Files + " tree=" + ch.Tree +
            " record=" + ch.Record + " signature=" + ch.Signature +
            " · " + Sig(v.Signature) + " · digest=" + v.Digest;
        var bad = "";
        foreach (var it in v.Issues)
        {
            bad += "\n! " + it.Code + " " + it.Path + ": " + it.Message + " → " + it.Fix;
        }
        if (bad.Length > 0) VerifyResultText.Text += bad;
        StatusText.Text = "验签完成：" + v.Verdict;
    }

    private void ApplyOperation(CoreResponse res)
    {
        var o = PackageSourceViewParser.Operation(res);
        if (o is null)
        {
            ErrorText.Text = Err(res);
            OperationResultText.Text = "操作失败：" + Err(res);
            StatusText.Text = "写操作失败（未留半成品）：" + Err(res);
            return;
        }
        var adv = o.LockAdvisory;
        var parts = new List<string>
        {
            "action=" + o.Action + " ok=" + o.Ok + " id=" + o.Id + " version=" + o.Version +
            " from_version=" + o.FromVersion + " already=" + o.Already,
            "lock_advisory: changed=" + adv.Changed + " · " + adv.Message,
        };
        if (o.Record is { } rec) parts.Add("record: id=" + rec.Id + " state=" + rec.State + " path=" + rec.Path + " install_digest=" + rec.InstallDigest);
        if (o.Removed is { } rem) parts.Add("removed: install_id=" + rem.InstallId + " path=" + rem.Path + " record_path=" + rem.RecordPath);
        if (o.LocalRepo is not null) parts.Add("local_repo=" + o.LocalRepo);
        foreach (var w in o.Warnings)
        {
            parts.Add("warn " + w.Code + ": " + w.Message + " → " + w.Fix);
        }
        var deps = new List<string>();
        foreach (var d in o.Dependents)
        {
            deps.Add(d.Id + "@" + d.Version);
        }
        DependentsText.Text = deps.Count == 0 ? "依赖者：无" : "依赖者（未删/未回滚）：" + string.Join(", ", deps);
        if (o.Audit is { } audit) parts.Add("audit event_digest=" + audit.EventDigest + " at=" + audit.At + " by=" + audit.By);
        OperationResultText.Text = string.Join("\n", parts);
        StatusText.Text = "写操作完成：" + o.Action + " " + o.Id + "@" + o.Version + "（只写本地安装库；源与其它已装包未动，旧单旧锁不变）";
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
        var svc = _svc.PackageSources!;
        var call = new PackageSourcePageViewModel(svc).Install(SourceArg(), (IdBox.Text ?? "").Trim(), VersionBox.Text, TrustBox.Text, true);
        ApplyOperation(call.Response);
    }

    private void OnUpgrade(object sender, RoutedEventArgs e)
    {
        if (!Ready() || !ConfirmOk()) return;
        var svc = _svc.PackageSources!;
        var call = new PackageSourcePageViewModel(svc).Upgrade((IdBox.Text ?? "").Trim(), SourceArg(), VersionBox.Text, TrustBox.Text, true);
        ApplyOperation(call.Response);
    }

    private void OnUninstall(object sender, RoutedEventArgs e)
    {
        if (!Ready() || !ConfirmOk()) return;
        var svc = _svc.PackageSources!;
        var call = new PackageSourcePageViewModel(svc).Uninstall((IdBox.Text ?? "").Trim(), VersionBox.Text, true, AckDependentsCheck.IsChecked == true);
        ApplyOperation(call.Response);
    }

    private void OnAudit(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var svc = _svc.PackageSources!;
        var call = new PackageSourcePageViewModel(svc).Audit();
        AuditList.Items.Clear();
        if (call.Value is not { } a)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = "审计失败：" + Err(call.Response);
            return;
        }
        StatusText.Text = "审计事件 count=" + a.CountText + "（每条 event_digest 可复算：源路径/摘要/签名者/前后状态/by/at）";
        foreach (var ev in a.Events)
        {
            AuditList.Items.Add(ev.Action + " " + ev.InstallId + " " + ev.PackageId + "@" + ev.PackageVersion +
                " digest=" + ShortDigest(ev.PackageDigest) + " " + Sig(ev.Signature) +
                " at=" + ev.At + " by=" + ev.By + " event_digest=" + ev.EventDigest);
        }
    }
}
