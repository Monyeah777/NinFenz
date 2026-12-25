namespace NFStudio.App.Core.Domain.OfflineTaskPackage;

/// <summary>A-02：OfflineTaskPackagePage 的 typed 状态：最近一次成功展示的 export / inspect / verify /
/// list / run-result / import-result / confirm / result-show / result-verify / result-list。
/// 旧页这些结果全部只存在于局部变量；VM 只保存 typed view 供后续扩展，不接触 JSON 或 XAML、不发服务调用。</summary>
public sealed class OfflineTaskPackagePageViewModel
{
    public OfflineTaskPackageExportView? LastExport { get; private set; }
    public OfflineTaskPackageInspectView? LastInspect { get; private set; }
    public OfflineTaskPackageVerifyView? LastVerify { get; private set; }
    public OfflineTaskPackageListView? LastList { get; private set; }
    public OfflineTaskPackageRunResultView? LastRunResult { get; private set; }
    public OfflineTaskPackageImportResultView? LastImportResult { get; private set; }
    public OfflineTaskPackageConfirmView? LastConfirm { get; private set; }
    public OfflineTaskPackageResultShowView? LastResultShow { get; private set; }
    public OfflineTaskPackageResultVerifyView? LastResultVerify { get; private set; }
    public OfflineTaskPackageResultListView? LastResultList { get; private set; }

    public void AcceptExport(OfflineTaskPackageExportView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastExport = view;
    }

    public void AcceptInspect(OfflineTaskPackageInspectView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastInspect = view;
    }

    public void AcceptVerify(OfflineTaskPackageVerifyView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastVerify = view;
    }

    public void AcceptList(OfflineTaskPackageListView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastList = view;
    }

    public void AcceptRunResult(OfflineTaskPackageRunResultView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastRunResult = view;
    }

    public void AcceptImportResult(OfflineTaskPackageImportResultView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastImportResult = view;
    }

    public void AcceptConfirm(OfflineTaskPackageConfirmView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastConfirm = view;
    }

    public void AcceptResultShow(OfflineTaskPackageResultShowView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastResultShow = view;
    }

    public void AcceptResultVerify(OfflineTaskPackageResultVerifyView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastResultVerify = view;
    }

    public void AcceptResultList(OfflineTaskPackageResultListView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastResultList = view;
    }

    public void Clear()
    {
        LastExport = null;
        LastInspect = null;
        LastVerify = null;
        LastList = null;
        LastRunResult = null;
        LastImportResult = null;
        LastConfirm = null;
        LastResultShow = null;
        LastResultVerify = null;
        LastResultList = null;
    }
}
