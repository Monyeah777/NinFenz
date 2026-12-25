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
        "要点 " + Long(view.Count) + " 条（扫描 " + Long(view.Scanned) + " 条记录）· 无效记录 "
        + (view.Invalid?.Count ?? 0) + " 条";

    public static string CreatedStatus(PointOperationView view) =>
        "要点" + (view.Already == true ? "已存在(already)" : "已创建") + "：" + view.Point?.Id
        + " v" + Long(view.Point?.Version) + " · point_digest=" + view.Point?.PointDigest;

    public static string DetailText(PointShowView view)
    {
        var p = view.Point;
        return "要点 " + p?.Id + " v" + Long(p?.Version) + "/" + Long(view.CurrentVersion) + " · "
            + (view.State == "valid" ? "✓ VALID" : "⚠ INVALID") + " · " + p?.Title
            + " · labels=" + NodeText(p?.Labels) + " · updated_at=" + p?.UpdatedAt + " by=" + p?.By
            + " · point_digest=" + p?.PointDigest + " · is_current=" + Bool(view.IsCurrent)
            + "\nstatement（唯一 canonical 文本）: " + p?.Statement;
    }

    public static string IssueLine(PointIssueView issue) =>
        "[" + issue.Code + "] " + issue.Path + " · " + issue.Message + " → 修复：" + issue.Fix;

    public static string IssuesError(IReadOnlyList<PointIssueView?> issues)
    {
        var lines = new List<string>();
        foreach (var issue in issues) if (issue is not null) lines.Add(IssueLine(issue));
        return "来源/证据问题（要点仍可读，但不构成有效依据）：" + string.Join("\n", lines);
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
        "来源定位（选中来源后显示可跳 locator；claim 是证据层，不在本页修改）：" + (count == 0 ? "无" : "共 " + count + " 条");

    /// <summary>旧 ShowSourceJump：claim_id 非空走 claim 分支，否则走 input 分支。</summary>
    public static string SourceJump(PointSourceRefView o)
    {
        if (!string.IsNullOrEmpty(o.ClaimId))
        {
            var lp = o.LedgerPath ?? "";
            if (lp.Length == 0) lp = "claim-ledgers/" + o.LedgerId + ".json";
            return "跳来源（claim，证据层）：" + lp + "#/claims/" + o.ClaimId + " · ledger_sha256=" + o.LedgerSha256
                + " · evidence=claim-evidence/" + o.EvidenceSha256 + ".json · claim 仍是依据，要点只是表述";
        }
        return "跳来源（input）：locator=" + o.Locator + " · kind=" + o.Kind + " · id=" + o.Id
            + " · sha256=" + o.Digest + "（root 内相对路径，摘要不符即 invalid）";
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
        return "版本历史（旧版本仍可读，不可无版本覆盖）：" + string.Join("；", lines);
    }

    public static string HistoryText(string id) =>
        "旧版本仍可读：nf point show " + id + " --version N；旧 view 的旧渲染保留在 point-view-history/" + id + "/。";

    public static string UsageSummaryText(PointUsageView u)
    {
        var sm = u.Summary;
        var bf = u.ByForm;
        return "被谁引用：total=" + Long(sm?.Total) + " fresh=" + Long(sm?.Fresh) + " stale=" + Long(sm?.Stale)
            + " · by_form longform=" + Long(bf?.Longform) + " card=" + Long(bf?.Card) + " qa=" + Long(bf?.Qa)
            + " · point_state=" + (u.PointState == "valid" ? "✓ VALID" : "⚠ INVALID")
            + " · usage_digest=" + u.UsageDigest + " · scope=" + NodeText(u.Scope);
    }

    public static string UsageLine(int i, PointUsageRowView row) =>
        i.ToString(CultureInfo.InvariantCulture) + "｜[" + row.Form + "] "
        + (row.Stale == true ? "⚠ STALE（需重渲染）" : "✓ FRESH") + " · doc=" + row.Doc + " path=" + row.Path
        + " · view=" + row.ViewId + " · point v" + Long(row.PointVersion);

    public static string UsageInvalidError(IReadOnlyList<PointInvalidView?> invalid)
    {
        var msgs = new List<string>();
        foreach (var v in invalid) if (v is not null) msgs.Add(v.Path + "（" + v.Message + "）");
        return "无效 view 记录（不静默漏）：" + string.Join("；", msgs);
    }

    public static string UsageJumpText(PointUsageRowView row) =>
        "跳引用（" + row.Form + " · " + (row.Stale == true ? "⚠ STALE" : "✓ FRESH") + "）：locator=" + row.Locator
        + " · address=" + row.Address + " · doc=" + row.Doc + " path=" + row.Path + " · view=" + row.ViewId
        + " · 所钉 point v" + Long(row.PointVersion) + " digest=" + row.PointDigest;

    public static string PreviewFromUsageText(PointViewStateView st) =>
        "从引用跳转到 view " + st.ViewId + "：form=" + st.Form + " state=" + st.State + " · 渲染=" + st.RenderedText
        + (st.Stale == true ? " · ⚠ 旧 view 仍钉 v" + Long(st.PointVersion) + "，当前 point v" + Long(st.CurrentPointVersion) + "，不得当最新" : "");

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
                if (f == "longform") longform = "（未绑定 longform view：点「应用到三形态」）";
                else if (f == "card") card = "（未绑定 card view：点「应用到三形态」）";
                else { qaQuestion = ""; qaAnswer = "（未绑定 qa view：点「应用到三形态」）"; }
                continue;
            }
            any = true;
            var st = v.State ?? "";
            var mark = st == "fresh" ? "✓ FRESH" : (st == "stale" ? "⚠ STALE" : "⚠ INVALID");
            states.Add(f + "=" + mark + "（v" + Long(v.PointVersion) + "→当前 v" + Long(v.CurrentPointVersion) + "）");
            if (st == "stale") states.Add(f + " 需 nf point render / 点「重渲染该点三形态」");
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
            StateText = any ? "三形态状态：" + string.Join(" · ", states) : "尚无 view（三个形态都只引用 point，不复制正文）。",
            DigestText = string.Join("\n", digests),
        };
    }

    public static string EditAlreadyStatus(PointOperationView view) =>
        "无变更：仍是 v" + Long(view.Point?.Version) + "（零写入）。";

    public static string EditSavedStatus(PointOperationView view) =>
        "已保存 statement：v" + Long(view.PreviousVersion) + " → v" + Long(view.Point?.Version)
        + " · changed=" + NodeText(view.Changed) + " · point_digest=" + view.Point?.PointDigest
        + "；旧 view 现在 stale，点「重渲染该点三形态」同步。";

    public static string RerenderStatus(PointRenderView view) =>
        "重渲染完成：changed=" + Long(view.Changed) + " total=" + Long(view.Total)
        + (view.Already == true ? "（已同步，零写入）" : "") + " · point v" + Long(view.PointVersion)
        + " digest=" + view.PointDigest + "；三形态已从同一 statement 同步。";
}
