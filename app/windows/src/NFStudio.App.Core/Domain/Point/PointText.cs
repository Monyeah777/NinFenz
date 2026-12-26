using System.Globalization;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.Point;

/// <summary>A-02：PointPage 的展示文案；输入全部是 typed view，输出与旧页面逐字一致（含空格/中点/箭头/全角标点）。</summary>
public static class PointText
{
    public static string Long(long? value) => value.HasValue ? value.Value.ToString(CultureInfo.InvariantCulture) : "";

    /// <summary>旧页面 S(JsonNode) 对布尔标量的输出（小写 true/false）；null 为空。</summary>
    public static string Bool(bool? value) => value.HasValue ? (value.Value ? "true" : "false") : "";

    /// <summary>与旧 PageUi.S 等价：字符串取原文，其他标量/对象/数组取默认序列化的 JSON 文本（含转义），null 为空。</summary>
    public static string NodeText(JsonElement? element)
    {
        if (element is null) return "";
        var value = element.Value;
        return value.ValueKind switch
        {
            JsonValueKind.String => value.GetString() ?? "",
            JsonValueKind.Null or JsonValueKind.Undefined => "",
            _ => JsonSerializer.Serialize(value),
        };
    }

    public static string ListLine(int pos, PointListItemView p) =>
        pos.ToString(CultureInfo.InvariantCulture) + "｜" + p.Id + " v" + Long(p.Version)
        + " · [" + (p.State == "valid" ? "✓ VALID" : "⚠ INVALID") + "]"
        + " · usage=" + Long(p.Usage?.Total) + "(stale=" + Long(p.Usage?.Stale) + ")"
        + " · " + p.Title + " — " + p.Statement;

    public static string LibraryStatus(PointListView view) =>
        CoreUxText.Format("UxCode_Point_LibraryStatusFormat", Long(view.Count), Long(view.Scanned), view.Invalid?.Count ?? 0);

    public static string CreatedStatus(PointOperationView view) =>
        view.Already == true
            ? CoreUxText.Format("UxCode_Point_CreatedAlreadyFormat", view.Point?.Id, Long(view.Point?.Version), view.Point?.PointDigest)
            : CoreUxText.Format("UxCode_Point_CreatedFormat", view.Point?.Id, Long(view.Point?.Version), view.Point?.PointDigest);

    public static string DetailText(PointShowView view)
    {
        var p = view.Point;
        return CoreUxText.Format("UxCode_Point_DetailFormat", p?.Id, Long(p?.Version), Long(view.CurrentVersion),
            view.State == "valid" ? "✓ VALID" : "⚠ INVALID", p?.Title,
            NodeText(p?.Labels), p?.UpdatedAt, p?.By, p?.PointDigest, Bool(view.IsCurrent), p?.Statement);
    }

    public static string IssueLine(PointIssueView issue) =>
        CoreUxText.Format("UxCode_Point_IssueLineFormat", issue.Code, issue.Path, issue.Message, issue.Fix);

    public static string IssuesError(IReadOnlyList<PointIssueView?> issues)
    {
        var lines = new List<string>();
        foreach (var issue in issues) if (issue is not null) lines.Add(IssueLine(issue));
        return CoreUxText.Get("UxCode_Point_IssuesHeader") + string.Join("\n", lines);
    }

    public static string SourceLine(int idx, PointSourceRefView s)
    {
        var prefix = idx.ToString(CultureInfo.InvariantCulture);
        if (s.ListKind == "claim")
            return prefix + "｜claim · ledger=" + s.LedgerId + " · claim=" + s.ClaimId
                + " · evidence_sha256=" + s.EvidenceSha256;
        return prefix + "｜input · " + s.Kind + " · " + s.Id + " · locator=" + s.Locator + " · digest=" + s.Digest;
    }

    public static string SourceSummaryText(int count) =>
        CoreUxText.Get("UxCode_Point_SourceSummaryHeader")
        + (count == 0 ? CoreUxText.Get("UxCode_Point_SourceSummaryNone")
                      : CoreUxText.Format("UxCode_Point_SourceSummaryCountFormat", count));

    /// <summary>旧 ShowSourceJump：claim_id 非空走 claim 分支，否则走 input 分支。</summary>
    public static string SourceJump(PointSourceRefView o)
    {
        if (!string.IsNullOrEmpty(o.ClaimId))
        {
            var lp = o.LedgerPath ?? "";
            if (lp.Length == 0) lp = "claim-ledgers/" + o.LedgerId + ".json";
            return CoreUxText.Format("UxCode_Point_SourceJumpClaimFormat", lp, o.ClaimId, o.LedgerSha256, o.EvidenceSha256);
        }
        return CoreUxText.Format("UxCode_Point_SourceJumpInputFormat", o.Locator, o.Kind, o.Id, o.Digest);
    }

    public static string VersionsText(IReadOnlyList<PointVersionView?>? versions)
    {
        var lines = new List<string>();
        if (versions is not null)
            foreach (var vo in versions)
            {
                if (vo is null) continue;
                var digest = vo.PointDigest ?? "";
                lines.Add("v" + Long(vo.Version) + (vo.IsCurrent == true ? "★" : "") + " · "
                    + digest.Substring(0, Math.Min(12, digest.Length)) + " · " + vo.UpdatedAt + " by " + vo.By);
            }
        return CoreUxText.Get("UxCode_Point_VersionsHeader") + string.Join(CoreUxText.Get("UxCode_Point_ListSeparator"), lines);
    }

    public static string HistoryText(string id) =>
        CoreUxText.Format("UxCode_Point_HistoryFormat", id);

    public static string UsageSummaryText(PointUsageView u)
    {
        var sm = u.Summary;
        var bf = u.ByForm;
        return CoreUxText.Format("UxCode_Point_UsageSummaryFormat",
            Long(sm?.Total), Long(sm?.Fresh), Long(sm?.Stale),
            Long(bf?.Longform), Long(bf?.Card), Long(bf?.Qa),
            u.PointState == "valid" ? "✓ VALID" : "⚠ INVALID",
            u.UsageDigest, NodeText(u.Scope));
    }

    public static string UsageLine(int i, PointUsageRowView row) =>
        i.ToString(CultureInfo.InvariantCulture) + "｜[" + row.Form + "] "
        + (row.Stale == true ? CoreUxText.Get("UxCode_Point_UsageLineStale") : "✓ FRESH") + " · doc=" + row.Doc + " path=" + row.Path
        + " · view=" + row.ViewId + " · point v" + Long(row.PointVersion);

    public static string UsageInvalidError(IReadOnlyList<PointInvalidView?> invalid)
    {
        var msgs = new List<string>();
        foreach (var v in invalid) if (v is not null) msgs.Add(CoreUxText.Format("UxCode_Point_InvalidViewItemFormat", v.Path, v.Message));
        return CoreUxText.Get("UxCode_Point_UsageInvalidHeader") + string.Join(CoreUxText.Get("UxCode_Point_ListSeparator"), msgs);
    }

    public static string UsageJumpText(PointUsageRowView row) =>
        CoreUxText.Format("UxCode_Point_UsageJumpFormat", row.Form, row.Stale == true ? "⚠ STALE" : "✓ FRESH",
            row.Locator, row.Address, row.Doc, row.Path, row.ViewId, Long(row.PointVersion), row.PointDigest);

    public static string PreviewFromUsageText(PointViewStateView st) =>
        CoreUxText.Format("UxCode_Point_PreviewFromUsageFormat", st.ViewId, st.Form, st.State, st.RenderedText)
        + (st.Stale == true ? CoreUxText.Format("UxCode_Point_PreviewFromUsageStaleSuffixFormat", Long(st.PointVersion), Long(st.CurrentPointVersion)) : "");

    /// <summary>三形态预览：按 longform/card/qa 顺序归并；缺失形态给旧页的「未绑定」提示，旧 view 标 fresh/stale/invalid。</summary>
    public static PointPreviewView Preview(PointViewsView view)
    {
        var any = false;
        var states = new List<string>();
        var digests = new List<string>();
        var byForm = new Dictionary<string, PointViewStateView>();
        if (view.Views is not null)
            foreach (var v in view.Views)
                if (v is not null) byForm[v.Form ?? ""] = v;
        string longform = "", card = "", qaQuestion = "", qaAnswer = "";
        foreach (var f in new[] { "longform", "card", "qa" })
        {
            if (!byForm.TryGetValue(f, out var v))
            {
                if (f == "longform") longform = CoreUxText.Get("UxCode_Point_UnboundLongformView");
                else if (f == "card") card = CoreUxText.Get("UxCode_Point_UnboundCardView");
                else { qaQuestion = ""; qaAnswer = CoreUxText.Get("UxCode_Point_UnboundQaView"); }
                continue;
            }
            any = true;
            var st = v.State ?? "";
            var mark = st == "fresh" ? "✓ FRESH" : (st == "stale" ? "⚠ STALE" : "⚠ INVALID");
            states.Add(CoreUxText.Format("UxCode_Point_StateItemFormat", f, mark, Long(v.PointVersion), Long(v.CurrentPointVersion)));
            if (st == "stale") states.Add(CoreUxText.Format("UxCode_Point_StaleHintFormat", f));
            if (f == "longform") longform = v.RenderedText ?? "";
            else if (f == "card") card = v.RenderedText ?? "";
            else { qaQuestion = "Q: " + (v.View?.Question ?? ""); qaAnswer = v.RenderedText ?? ""; }
            digests.Add(f + ": view=" + v.ViewId + " · render_digest=" + v.RenderDigest + " · point_digest=" + v.PointDigest);
        }
        return new PointPreviewView
        {
            Longform = longform,
            Card = card,
            QaQuestion = qaQuestion,
            QaAnswer = qaAnswer,
            StateText = any ? CoreUxText.Format("UxCode_Point_PreviewStateFormat", string.Join(" · ", states)) : CoreUxText.Get("UxCode_Point_NoViews"),
            DigestText = string.Join("\n", digests),
        };
    }

    public static string EditAlreadyStatus(PointOperationView view) =>
        CoreUxText.Format("UxCode_Point_EditAlreadyFormat", Long(view.Point?.Version));

    public static string EditSavedStatus(PointOperationView view) =>
        CoreUxText.Format("UxCode_Point_EditSavedFormat", Long(view.PreviousVersion), Long(view.Point?.Version),
            NodeText(view.Changed), view.Point?.PointDigest);

    public static string RerenderStatus(PointRenderView view) =>
        CoreUxText.Format("UxCode_Point_RerenderFormat", Long(view.Changed), Long(view.Total),
            view.Already == true ? CoreUxText.Get("UxCode_Point_AlreadySyncedSuffix") : "",
            Long(view.PointVersion), view.PointDigest);
}
