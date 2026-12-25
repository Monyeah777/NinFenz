namespace NFStudio.App.Core.Domain.Stale;

/// <summary>A-02：StalePage 旧展示文案的 typed 等价物——逐字保留（含 ⚠ STALE / ？UNKNOWN / ✓ FRESH 图标、全角标点与 →）。
/// 页面只负责把控件文本设为这些函数的返回值；不改文案措辞、标点与空格。</summary>
public static class StaleText
{
    public static string Icon(string state) =>
        state == "stale" ? "⚠ STALE" : (state == "unknown" ? "？UNKNOWN" : "✓ FRESH");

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
    public static string ListItem(int index, StaleItemView it) => index + "｜" + ItemLine(it);

    /// <summary>旧 FillReport 里由 stale_items/unknown_items 生成的阻断行。</summary>
    public static string ItemBlocker(StaleItemView it) =>
        "阻断 [" + (it.State == "stale" ? "data_stale" : "data_stale_unknown") + "] "
        + it.Kind + " " + it.Id + " · path=" + it.Path + " · reason=" + it.Reason
        + " → 修复：nf stale recompute --confirm（只重算受影响项）；ignore 只记录 ack，不解除阻断";

    public static string AllFreshDetail() => "无受影响项。";
    public static string AllFreshDigest(StaleReportView r) => "report_digest=" + r.ReportDigest;
    public static string AllFreshOldDraft() => "没有旧稿需要标注：当前产物与活动数据集摘要一致。";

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
        "旧稿（基于旧数据，不是新数）：id=" + it.Id + " · 旧值=" + it.RecordedValue
        + " · 旧显示=" + it.RecordedDisplay + " · 旧 value_digest=" + it.ValueDigest
        + " · 它记录的 dataset_digest=" + it.RecordedDatasetDigest
        + " · 当前活动 dataset_digest=" + it.CurrentDatasetDigest
        + " · 原因=" + it.Reason + "。该内容不是新数；交付前请重算受影响部分。";

    /// <summary>旧 ShowDetail 的 current_error 文案。</summary>
    public static string CurrentError(StaleErrorView ce) =>
        "当前数据集上重算会失败：" + ce.Code + " · " + ce.Message + " · 修复：" + ce.Fix;

    public static string CheckStatus(StaleReportView r) =>
        "检查完成（只读）：state=" + r.State + "；旧稿可看但已标 stale，交付前预检会阻断未处理项。";

    /// <summary>旧 OnPreflight 的 PreflightText。</summary>
    public static string PreflightLine(StalePreflightView pf) =>
        "交付前预检：can_deliver=" + pf.CanDeliver + " · state=" + pf.State
        + " · stale=" + pf.Summary.Stale + " unknown=" + pf.Summary.Unknown
        + " · blockers=" + pf.BlockerCount + " · report_digest=" + pf.ReportDigest;

    /// <summary>旧 OnPreflight 的 blockers[] 行。</summary>
    public static string BlockerLine(StaleBlockerView b) =>
        "阻断 [" + b.Code + "] " + b.Kind + " " + b.Id
        + " · path=" + b.Path + " · " + b.Message + " → 修复：" + b.Fix;

    public static string PreflightStatus(bool canDeliver) => canDeliver
        ? "预检通过：无 stale、无 unknown，可按新稿交付。"
        : "预检未通过：不得当新数交付；先重算受影响部分（ignore 只记录 ack，不解除阻断）。";

    /// <summary>旧 OnShowReports 的已保存报告行。</summary>
    public static string ReportRow(StaleReportRowView row) =>
        "已保存报告 · " + row.Id + " · state=" + row.State + " · path=" + row.Path + " · report_digest=" + row.ReportDigest;

    public static string ReportsStatus(int count) =>
        "已保存报告 " + count + " 份（按 report_digest 不可变保存，可回看旧报告）。";

    /// <summary>旧 OnRecompute 成功分支的 ResultText。</summary>
    public static string RecomputeResult(StaleRecomputeView op) =>
        "重算完成（before=" + op.ReportBeforeDigest + " → after=" + op.ReportAfterDigest + "）"
        + " · changed=" + op.ChangedCount + " · path=" + op.Path;

    public static string RecomputeDoneStatus() =>
        "只重算了 stale 受影响项；fresh 节点字节不变；旧值/旧 trace/旧 report 保留。";

    /// <summary>旧 OnRecompute 失败分支的 failed[] 行。</summary>
    public static string FailureLine(StaleFailureView f) =>
        "[" + f.Code + "] " + f.Path + " · " + f.Message + " → 修复：" + f.Fix;

    public static string RecomputeFailedResult() => "重算失败（整次回滚，无半写）：仍保持 stale/blocked。";

    public static string RecomputeFailedStatus() =>
        "重算失败：旧值与旧报告保留，未变 fresh；按 code/path/fix 修复后重试。";

    /// <summary>旧 OnIgnore 成功分支的 ResultText。</summary>
    public static string IgnoreResult(StaleIgnoreView op) =>
        "已记录 ignore ack（already=" + op.Already + "，by=" + op.By + "）· acks=" + op.AcksCount;

    public static string IgnoreStatus() =>
        "已记录暂不重算：内容仍 stale，can_deliver 仍为 false（ignore 不解除交付阻断）。";

    public static string ViewOldStatus() =>
        "正在查看旧稿：内容基于旧数据（不是新数），已显式标 stale；可一键重算受影响部分。";

    public static string ViewOldNoSelection() => "先在列表中选择一个 stale 项，再查看旧稿。";

    public static string RecomputeUnconfirmed() =>
        "重算会写入节点与输出；请先勾选「我确认本次写入（需确认）」。缺省不写入。";

    public static string IgnoreUnconfirmed() =>
        "ignore 是写入（记录 ack）：请先勾选确认（需确认）。";

    public static string IgnoreMissingBy() =>
        "ignore 必须填写记录人 by（谁）——不接受静默忽略。";
}

