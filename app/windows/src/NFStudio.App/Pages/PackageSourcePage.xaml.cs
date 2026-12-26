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
        RootText.Text = UxText.Format("UxCode_PackageSource_RootTextFormat",
            _svc.PackageSources?.Root ?? UxText.Get("UxCode_PackageSource_NotReadyParen"));
        LinksText.Text = UxText.Get("UxCode_PackageSource_LinksText");
        AvailableText.Text = UxText.Get("UxCode_PackageSource_AvailableHint");
        if (_svc.PackageSources is null)
        {
            StatusText.Text = UxText.Format("UxCode_PackageSource_ServiceNotReadyStatusFormat",
                _svc.Error ?? UxText.Get("UxCode_PackageSource_TryAgainLater"));
            return;
        }
        StatusText.Text = UxText.Get("UxCode_PackageSource_StatusReady");
    }


    private bool Ready()
    {
        if (_svc.PackageSources is null)
        {
            ErrorText.Text = UxText.Get("UxCode_PackageSource_ServiceNotReady");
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
            StatusText.Text = UxText.Format("UxCode_PackageSource_ListSourceFailedFormat", Err(call.Response));
            return;
        }
        var src = view.Source;
        StatusText.Text = UxText.Format("UxCode_PackageSource_ListSourceStatusFormat",
            src.Kind, src.Location, view.PackagesCount, view.InvalidCount, view.SourceDigest);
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
            StatusText.Text = UxText.Format("UxCode_PackageSource_ListInstalledFailedFormat", Err(call.Response));
            return;
        }
        StatusText.Text = UxText.Format("UxCode_PackageSource_ListInstalledStatusFormat",
            view.InstalledCount, view.UpgradesCount);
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
            ? UxText.Get("UxCode_PackageSource_NoUpgrades")
            : UxText.Format("UxCode_PackageSource_UpgradesAvailableFormat", upCount);
        // 列表项是文字行；单独保存可读详情在下方（选中/看详情）。
        DetailText.Text = string.Join("\n", lines);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_PackageSource_SelectRowOrEnterId"); return; }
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
            StatusText.Text = UxText.Format("UxCode_PackageSource_ShowDetailFailedFormat", Err(call.Response));
            return;
        }
        if (!d.Found)
        {
            DetailText.Text = UxText.Format("UxCode_PackageSource_PackageNotFoundDetailFormat", d.Context);
            SignatureText.Text = UxText.Get("UxCode_PackageSource_SignatureUnknownNotFound");
            StatusText.Text = UxText.Get("UxCode_PackageSource_PackageNotFound");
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
        SignatureText.Text = UxText.Format("UxCode_PackageSource_SignatureTextFormat",
            Sig(d.Signature), d.Valid, d.Installable, source.Kind, source.Digest);
        StatusText.Text = UxText.Format("UxCode_PackageSource_DetailStatusFormat",
            pkg.Id, pkg.Version, d.Context);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (!Ready()) return;
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = UxText.Get("UxCode_PackageSource_SelectRowOrEnterId"); return; }
        var svc = _svc.PackageSources!;
        var src = (SourceBox.Text ?? "").Trim();
        var call = new PackageSourcePageViewModel(svc).Verify(id, VersionBox.Text, src.Length > 0 && SourceList.SelectedItem is string ? src : null, TrustBox.Text);
        if (call.Value is not { } v)
        {
            ErrorText.Text = Err(call.Response);
            VerifyResultText.Text = UxText.Format("UxCode_PackageSource_VerifyFailedFormat", Err(call.Response));
            return;
        }
        var ch = v.Checks;
        VerifyResultText.Text = UxText.Format("UxCode_PackageSource_VerifyResultFormat",
            v.Target, v.Verdict, v.Ok, ch.Manifest, ch.Files, ch.Tree, ch.Record, ch.Signature,
            Sig(v.Signature), v.Digest);
        var bad = "";
        foreach (var it in v.Issues)
        {
            bad += "\n! " + it.Code + " " + it.Path + ": " + it.Message + " → " + it.Fix;
        }
        if (bad.Length > 0) VerifyResultText.Text += bad;
        StatusText.Text = UxText.Format("UxCode_PackageSource_VerifyDoneFormat", v.Verdict);
    }

    private void ApplyOperation(CoreResponse res)
    {
        var o = PackageSourceViewParser.Operation(res);
        if (o is null)
        {
            ErrorText.Text = Err(res);
            OperationResultText.Text = UxText.Format("UxCode_PackageSource_OperationFailedFormat", Err(res));
            StatusText.Text = UxText.Format("UxCode_PackageSource_WriteOperationFailedFormat", Err(res));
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
        DependentsText.Text = deps.Count == 0
            ? UxText.Get("UxCode_PackageSource_NoDependents")
            : UxText.Format("UxCode_PackageSource_DependentsPrefixFormat", string.Join(", ", deps));
        if (o.Audit is { } audit) parts.Add("audit event_digest=" + audit.EventDigest + " at=" + audit.At + " by=" + audit.By);
        OperationResultText.Text = string.Join("\n", parts);
        StatusText.Text = UxText.Format("UxCode_PackageSource_WriteOperationDoneFormat", o.Action, o.Id, o.Version);
        OnListInstalled(this, new RoutedEventArgs());
    }

    private bool ConfirmOk()
    {
        if (ConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = UxText.Get("UxCode_PackageSource_ConfirmRequired");
            StatusText.Text = UxText.Get("UxCode_PackageSource_NotConfirmedStatus");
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
            StatusText.Text = UxText.Format("UxCode_PackageSource_AuditFailedFormat", Err(call.Response));
            return;
        }
        StatusText.Text = UxText.Format("UxCode_PackageSource_AuditStatusFormat", a.CountText);
        foreach (var ev in a.Events)
        {
            AuditList.Items.Add(ev.Action + " " + ev.InstallId + " " + ev.PackageId + "@" + ev.PackageVersion +
                " digest=" + ShortDigest(ev.PackageDigest) + " " + Sig(ev.Signature) +
                " at=" + ev.At + " by=" + ev.By + " event_digest=" + ev.EventDigest);
        }
    }
}
