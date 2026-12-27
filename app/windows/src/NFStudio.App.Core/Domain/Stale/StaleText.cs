namespace NFStudio.App.Core.Domain.Stale;

/// <summary>A-02：StalePage 旧展示文案的 typed 等价物——逐字保留（含 ⚠ STALE / ？UNKNOWN / ✓ FRESH 图标、全角标点与 →）。
/// 页面只负责把控件文本设为这些函数的返回值；不改文案措辞、标点与空格。</summary>
public static class StaleText
{
    public static string Icon(string state) =>
        state == "stale" ? "⚠ STALE" : (state == "unknown" ? CoreUxText.Get("UxCode_StaleText_001") : "✓ FRESH");

    /// <summary>旧 Line(it)：状态图标 · kind · id · path=... · reason=...</summary>
    public static string ItemLine(StaleItemView it) =>
        Icon(it.State) + " · " + it.Kind + " · " + it.Id + " · path=" + it.Path + " · reason=" + it.Reason;

    /// <summary>旧 FillReport SummaryText：state/summary/preflight/report_digest/id 一行。</summary>
    public static string Summary(StaleReportView r) =>
        "state=" + r.State + " · stale=" + r.Summary.Stale + " fresh=" + r.Summary.Fresh
        + " unknown=" + r.Summary.Unknown + " · stale_outputs=" + r.Summary.StaleOutputs
        + " · blocking=" + r.Preflight.Blocking + " can_deliver=" + r.Preflight.CanDeliver
        + " · report_digest=" + r.ReportDigest + " · id=" + r.Id;

    /// <summary>旧 StaleList.Items.Add(idx + "｜" + Line(o))（全角 ｜ 是 SelectedItem 的解析锚点）。</summary>
    public static string ListItem(int index, StaleItemView it) => index + CoreUxText.Get("UxCode_StaleText_002") + ItemLine(it);

    /// <summary>旧 FillReport 里由 stale_items/unknown_items 生成的阻断行。</summary>
    public static string ItemBlocker(StaleItemView it) =>
        CoreUxText.Get("UxCode_StaleText_003") + (it.State == "stale" ? "data_stale" : "data_stale_unknown") + "] "
        + it.Kind + " " + it.Id + " · path=" + it.Path + " · reason=" + it.Reason
        + CoreUxText.Get("UxCode_StaleText_004");

    public static string AllFreshDetail() => CoreUxText.Get("UxCode_StaleText_005");
    public static string AllFreshDigest(StaleReportView r) => "report_digest=" + r.ReportDigest;
    public static string AllFreshOldDraft() => CoreUxText.Get("UxCode_StaleText_006");

    /// <summary>旧 ShowDetail 的 DetailText。</summary>
    public static string Detail(StaleItemView it) =>
        Icon(it.State) + " · kind=" + it.Kind + " · id=" + it.Id
        + " · name=" + it.Name + " · path=" + it.Path + " · source=" + it.Source
        + " · reason=" + it.Reason + " · slot=" + it.Slot + " · node_id=" + it.NodeId
        + " · document_id=" + it.DocumentId + " · target_ref=" + it.TargetRef;

    /// <summary>旧 ShowDetail 的 DigestText。</summary>
    public static string Digests(StaleItemView it) =>
        "recorded_digest=" + it.RecordedDigest + " → current_digest=" + it.CurrentDigest
        + " · value_digest=" + it.ValueDigest
        + " · computed=" + it.RecordedComputedDigest + " → " + it.CurrentComputedDigest
        + " · dataset=" + it.RecordedDatasetDigest + " → " + it.CurrentDatasetDigest
        + " · recorded_output_digest=" + it.RecordedOutputDigest;

    /// <summary>旧 ShowDetail 的 OldDraftText：明确「旧稿（基于旧数据，不是新数）」。</summary>
    public static string OldDraft(StaleItemView it) =>
        CoreUxText.Get("UxCode_StaleText_007") + it.Id + CoreUxText.Get("UxCode_StaleText_008") + it.RecordedValue
        + CoreUxText.Get("UxCode_StaleText_009") + it.RecordedDisplay + CoreUxText.Get("UxCode_StaleText_010") + it.ValueDigest
        + CoreUxText.Get("UxCode_StaleText_011") + it.RecordedDatasetDigest
        + CoreUxText.Get("UxCode_StaleText_012") + it.CurrentDatasetDigest
        + CoreUxText.Get("UxCode_StaleText_013") + it.Reason + CoreUxText.Get("UxCode_StaleText_014");

    /// <summary>旧 ShowDetail 的 current_error 文案。</summary>
    public static string CurrentError(StaleErrorView ce) =>
        CoreUxText.Get("UxCode_StaleText_015") + ce.Code + " · " + ce.Message + CoreUxText.Get("UxCode_StaleText_016") + ce.Fix;

    public static string CheckStatus(StaleReportView r) =>
        CoreUxText.Get("UxCode_StaleText_017") + r.State + CoreUxText.Get("UxCode_StaleText_018");

    /// <summary>旧 OnPreflight 的 PreflightText。</summary>
    public static string PreflightLine(StalePreflightView pf) =>
        CoreUxText.Get("UxCode_StaleText_019") + pf.CanDeliver + " · state=" + pf.State
        + " · stale=" + pf.Summary.Stale + " unknown=" + pf.Summary.Unknown
        + " · blockers=" + pf.BlockerCount + " · report_digest=" + pf.ReportDigest;

    /// <summary>旧 OnPreflight 的 blockers[] 行。</summary>
    public static string BlockerLine(StaleBlockerView b) =>
        CoreUxText.Get("UxCode_StaleText_003") + b.Code + "] " + b.Kind + " " + b.Id
        + " · path=" + b.Path + " · " + b.Message + CoreUxText.Get("UxCode_StaleText_020") + b.Fix;

    public static string PreflightStatus(bool canDeliver) => canDeliver
        ? CoreUxText.Get("UxCode_StaleText_021")
        : CoreUxText.Get("UxCode_StaleText_022");

    /// <summary>旧 OnShowReports 的已保存报告行。</summary>
    public static string ReportRow(StaleReportRowView row) =>
        CoreUxText.Get("UxCode_StaleText_023") + row.Id + " · state=" + row.State + " · path=" + row.Path + " · report_digest=" + row.ReportDigest;

    public static string ReportsStatus(int count) =>
        CoreUxText.Get("UxCode_StaleText_024") + count + CoreUxText.Get("UxCode_StaleText_025");

    /// <summary>旧 OnRecompute 成功分支的 ResultText。</summary>
    public static string RecomputeResult(StaleRecomputeView op) =>
        CoreUxText.Get("UxCode_StaleText_026") + op.ReportBeforeDigest + " → after=" + op.ReportAfterDigest + CoreUxText.Get("UxCode_StaleText_027")
        + " · changed=" + op.ChangedCount + " · path=" + op.Path;

    public static string RecomputeDoneStatus() =>
        CoreUxText.Get("UxCode_StaleText_028");

    /// <summary>旧 OnRecompute 失败分支的 failed[] 行。</summary>
    public static string FailureLine(StaleFailureView f) =>
        "[" + f.Code + "] " + f.Path + " · " + f.Message + CoreUxText.Get("UxCode_StaleText_020") + f.Fix;

    public static string RecomputeFailedResult() => CoreUxText.Get("UxCode_StaleText_029");

    public static string RecomputeFailedStatus() =>
        CoreUxText.Get("UxCode_StaleText_030");

    /// <summary>旧 OnIgnore 成功分支的 ResultText。</summary>
    public static string IgnoreResult(StaleIgnoreView op) =>
        CoreUxText.Get("UxCode_StaleText_031") + op.Already + CoreUxText.Get("UxCode_StaleText_032") + op.By + CoreUxText.Get("UxCode_StaleText_033") + op.AcksCount;

    public static string IgnoreStatus() =>
        CoreUxText.Get("UxCode_StaleText_034");

    public static string ViewOldStatus() =>
        CoreUxText.Get("UxCode_StaleText_035");

    public static string ViewOldNoSelection() => CoreUxText.Get("UxCode_StaleText_036");

    public static string RecomputeUnconfirmed() =>
        CoreUxText.Get("UxCode_StaleText_037");

    public static string IgnoreUnconfirmed() =>
        CoreUxText.Get("UxCode_StaleText_038");

    public static string IgnoreMissingBy() =>
        CoreUxText.Get("UxCode_StaleText_039");
}

