using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Stale;

/// <summary>A-02：核心响应 → StalePage typed view 的唯一解析边界。
/// schema 判定与旧页一致：check=nf-data-stale/1，preflight=nf-data-stale-preflight/1；
/// show 只在 reports 是 JSON array 时非 null；recompute 根 object 即非 null（ok/report 判读留给页面分支）；
/// ignore 只在 report 是 object 时非 null。嵌套 report 不再校验 schema（旧 FillReport 也不校验）。</summary>
public static class StaleParser
{
    public const string ReportSchema = "nf-data-stale/1";
    public const string PreflightSchema = "nf-data-stale-preflight/1";

    /// <summary>旧页 OnCheck：结果根是 JSON object 且 schema == nf-data-stale/1。</summary>
    public static StaleReportView? Check(CoreResponse response)
    {
        var root = StaleJson.Root(response);
        if (root is null) return null;
        if (StaleJson.Read(root, "schema") != ReportSchema) return null;
        return ParseReport(root);
    }

    /// <summary>旧 FillReport 的数据面：summary/preflight 缺失或非 object → 全空串。</summary>
    public static StaleReportView? ParseReport(JsonElement? root)
    {
        if (root is null) return null;
        var staleItems = ParseItems(root, "stale_items");
        var unknownItems = ParseItems(root, "unknown_items");
        var items = new List<StaleItemView>(staleItems.Count + unknownItems.Count);
        items.AddRange(staleItems);
        items.AddRange(unknownItems);
        var preflight = StaleJson.Object(root, "preflight");
        return new StaleReportView
        {
            Schema = StaleJson.Read(root, "schema"),
            Id = StaleJson.Read(root, "id"),
            State = StaleJson.Read(root, "state"),
            ReportDigest = StaleJson.Read(root, "report_digest"),
            Summary = ParseSummary(root),
            Preflight = new StaleReportPreflightView
            {
                Blocking = StaleJson.Read(preflight, "blocking"),
                CanDeliver = StaleJson.Read(preflight, "can_deliver"),
            },
            StaleItems = staleItems,
            UnknownItems = unknownItems,
            Items = items,
        };
    }

    /// <summary>旧页 OnPreflight：schema=preflight + blockers 原始数组长度 + report 存在时才 FillReport。</summary>
    public static StalePreflightView? Preflight(CoreResponse response)
    {
        var root = StaleJson.Root(response);
        if (root is null) return null;
        if (StaleJson.Read(root, "schema") != PreflightSchema) return null;
        var blockers = new List<StaleBlockerView>();
        foreach (var b in StaleJson.ObjectItems(root, "blockers"))
            blockers.Add(new StaleBlockerView
            {
                Code = StaleJson.Read(b, "code"),
                Kind = StaleJson.Read(b, "kind"),
                Id = StaleJson.Read(b, "id"),
                Path = StaleJson.Read(b, "path"),
                Message = StaleJson.Read(b, "message"),
                Fix = StaleJson.Read(b, "fix"),
            });
        return new StalePreflightView
        {
            Schema = StaleJson.Read(root, "schema"),
            State = StaleJson.Read(root, "state"),
            ReportDigest = StaleJson.Read(root, "report_digest"),
            CanDeliver = StaleJson.Read(root, "can_deliver"),
            CanDeliverTruth = StaleJson.Truth(root, "can_deliver"),
            Summary = ParseSummary(root),
            Blockers = blockers,
            BlockerCount = StaleJson.ArrayCount(root, "blockers"),
            Report = ParseReport(StaleJson.Object(root, "report")),
        };
    }

    /// <summary>旧页 OnShowReports：结果根是 JSON object 且 reports 属性是 JSON array。</summary>
    public static StaleReportsView? Show(CoreResponse response)
    {
        var root = StaleJson.Root(response);
        if (root is null) return null;
        if (!StaleJson.IsArray(root, "reports")) return null;
        var rows = new List<StaleReportRowView>();
        foreach (var r in StaleJson.ObjectItems(root, "reports"))
            rows.Add(new StaleReportRowView
            {
                Id = StaleJson.Read(r, "id"),
                State = StaleJson.Read(r, "state"),
                Path = StaleJson.Read(r, "path"),
                ReportDigest = StaleJson.Read(r, "report_digest"),
            });
        return new StaleReportsView
        {
            Schema = StaleJson.Read(root, "schema"),
            Count = StaleJson.ArrayCount(root, "reports"),
            Reports = rows,
        };
    }

    /// <summary>旧页 OnRecompute：结果根是 JSON object 即可读；成功分支 = ok 为 JSON true 且 report 是 object。</summary>
    public static StaleRecomputeView? Recompute(CoreResponse response)
    {
        var root = StaleJson.Root(response);
        if (root is null) return null;
        var failed = new List<StaleFailureView>();
        foreach (var f in StaleJson.ObjectItems(root, "failed"))
            failed.Add(new StaleFailureView
            {
                Code = StaleJson.Read(f, "code"),
                Path = StaleJson.Read(f, "path"),
                Message = StaleJson.Read(f, "message"),
                Fix = StaleJson.Read(f, "fix"),
            });
        return new StaleRecomputeView
        {
            Schema = StaleJson.Read(root, "schema"),
            Action = StaleJson.Read(root, "action"),
            Ok = StaleJson.Truth(root, "ok"),
            Report = ParseReport(StaleJson.Object(root, "report")),
            ReportBeforeDigest = StaleJson.Read(root, "report_before_digest"),
            ReportAfterDigest = StaleJson.Read(root, "report_after_digest"),
            ChangedCount = StaleJson.ArrayCount(root, "changed"),
            Path = StaleJson.Read(root, "path"),
            Failed = failed,
        };
    }

    /// <summary>旧页 OnIgnore：结果根是 JSON object 且 report 属性是 object 才进入成功分支。</summary>
    public static StaleIgnoreView? Ignore(CoreResponse response)
    {
        var root = StaleJson.Root(response);
        if (root is null) return null;
        var report = StaleJson.Object(root, "report");
        if (report is null) return null;
        return new StaleIgnoreView
        {
            Schema = StaleJson.Read(root, "schema"),
            Action = StaleJson.Read(root, "action"),
            Report = ParseReport(report) ?? new StaleReportView(),
            Already = StaleJson.Read(root, "already"),
            By = StaleJson.Read(root, "by"),
            AcksCount = StaleJson.ArrayCount(root, "acks"),
        };
    }

    /// <summary>旧页 sm = rep["summary"] as object ?? new()：非 object/缺失 → 各字段空串。</summary>
    public static StaleSummaryView ParseSummary(JsonElement? container)
    {
        var summary = StaleJson.Object(container, "summary");
        return new StaleSummaryView
        {
            Stale = StaleJson.Read(summary, "stale"),
            Fresh = StaleJson.Read(summary, "fresh"),
            Unknown = StaleJson.Read(summary, "unknown"),
            StaleOutputs = StaleJson.Read(summary, "stale_outputs"),
        };
    }

    private static List<StaleItemView> ParseItems(JsonElement? root, string name)
    {
        var list = new List<StaleItemView>();
        foreach (var e in StaleJson.ObjectItems(root, name)) list.Add(ParseItem(e));
        return list;
    }

    /// <summary>旧页 Line/ShowDetail 的读面：缺失/null 字段一律空串；current_error 只有 object 才非 null。</summary>
    public static StaleItemView ParseItem(JsonElement element)
    {
        var error = StaleJson.Object(element, "current_error");
        return new StaleItemView
        {
            State = StaleJson.Read(element, "state"),
            Kind = StaleJson.Read(element, "kind"),
            Id = StaleJson.Read(element, "id"),
            Name = StaleJson.Read(element, "name"),
            Path = StaleJson.Read(element, "path"),
            Source = StaleJson.Read(element, "source"),
            Reason = StaleJson.Read(element, "reason"),
            Slot = StaleJson.Read(element, "slot"),
            NodeId = StaleJson.Read(element, "node_id"),
            DocumentId = StaleJson.Read(element, "document_id"),
            TargetRef = StaleJson.Read(element, "target_ref"),
            RecordedDigest = StaleJson.Read(element, "recorded_digest"),
            CurrentDigest = StaleJson.Read(element, "current_digest"),
            ValueDigest = StaleJson.Read(element, "value_digest"),
            RecordedComputedDigest = StaleJson.Read(element, "recorded_computed_digest"),
            CurrentComputedDigest = StaleJson.Read(element, "current_computed_digest"),
            RecordedDatasetDigest = StaleJson.Read(element, "recorded_dataset_digest"),
            CurrentDatasetDigest = StaleJson.Read(element, "current_dataset_digest"),
            RecordedOutputDigest = StaleJson.Read(element, "recorded_output_digest"),
            RecordedValue = StaleJson.Read(element, "recorded_value"),
            RecordedDisplay = StaleJson.Read(element, "recorded_display"),
            CurrentError = error is null ? null : new StaleErrorView
            {
                Code = StaleJson.Read(error, "code"),
                Message = StaleJson.Read(error, "message"),
                Fix = StaleJson.Read(error, "fix"),
            },
        };
    }
}

