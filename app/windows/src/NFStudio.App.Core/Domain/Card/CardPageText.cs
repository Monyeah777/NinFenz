namespace NFStudio.App.Core.Domain.Card;

/// <summary>A-02：CardPage 旧展示文案的逐字搬运；只读 typed view，不接触 JSON。
/// P1-4：UI 文案经 CoreUxText 读 resw（zh-CN 逐字保留旧文案，en-US 英文）。</summary>
public static class CardPageText
{
    public static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    public static string DeckLine(CardListDeckView d) =>
        d.Id + " · " + d.Title + " · state=" + d.State + " · ready=" + d.Ready +
        " · cards=" + d.CardCount + " · pending(changed=" + d.Pending.Changed + " added=" + d.Pending.Added +
        " removed=" + d.Pending.Removed + " unchanged=" + d.Pending.Unchanged + ") · digest=" + Short(d.DeckDigest);

    public static string ListStatus(CardListView list) =>
        CoreUxText.Format("UxCode_Card_DomainListStatusFormat", list.Count);

    public static string RuleStatus(CardRuleView rr) =>
        CoreUxText.Format("UxCode_Card_DomainRuleStatusFormat", rr.Id, rr.Builtin, rr.Rule.Order,
            rr.Rule.Cover, rr.Rule.Body, rr.Rule.SourceFootnote, Short(rr.RuleDigest), rr.Valid);

    public static string CardTag(string state) =>
        state == "outdated" ? "[OUTDATED]" : (state == "invalid" ? "[INVALID]" : (state == "removed" ? "[REMOVED]" : "[fresh]"));

    public static string CardLine(CardItemView o)
    {
        var body = o.Body.Replace("\n", " / ");
        var bodyShort = body.Length > 48 ? body.Substring(0, 48) + "…" : body;
        return CardTag(o.State) + " #" + o.Ordinal + " " + o.Role + " · " + o.Title +
            " · " + bodyShort + " · tweaked=" + (o.Tweak is not null ? "true" : "false");
    }

    public static string DeckDigestLine(CardDeckView sh, string currentDigest) =>
        "deck_digest=" + currentDigest + " · state=" + sh.State + " · ready=" + sh.Ready +
        " · rule=" + sh.RuleId + " v" + sh.RuleVersion + " digest=" + Short(sh.RuleDigest) +
        " · rule_changed=" + sh.RuleChanged + " · source_graph=" + sh.SourceGraphId +
        " · source_version_digest=" + Short(sh.SourceVersionDigest) +
        (sh.Historical ? " · historical snapshot" : "");

    public static string IssuesText(CardDeckView sh) =>
        string.Join("\n", sh.Issues.Select(i => CoreUxText.Format("UxCode_Card_DomainIssueLineFormat", i.Code, i.Path, i.Message, i.Fix)));

    public static string LoadedStatus(CardDeckView sh, string id, int cardCount) =>
        sh.State == "outdated"
            ? CoreUxText.Format("UxCode_Card_DomainLoadedOutdatedStatusFormat", id, cardCount,
                sh.PendingSummary.Changed, sh.PendingSummary.Added, sh.PendingSummary.Removed, sh.PendingSummary.Unchanged)
            : CoreUxText.Format("UxCode_Card_DomainLoadedStatusFormat", id, cardCount);

    public static string CardDetail(CardItemView o, string selectedCard)
    {
        var ra = o.Rationale;
        var lines = new List<string>
        {
            "card " + selectedCard + " · role=" + o.Role + " · ordinal=" + o.Ordinal + " · state=" + o.State,
            "title: " + o.Title,
            "body: " + o.Body,
            "rationale: rule=" + ra.Rule + " rule_id=" + ra.RuleId + " basis=" + ra.Basis + " why=" + ra.Why + " path=" + ra.Path,
            "tweak=" + (o.Tweak?.RawJson ?? "null") + " · tweak_digest=" + o.TweakDigest
        };
        foreach (var r in o.SourceRefs)
        {
            lines.Add("source_ref: source_id=" + r.SourceId + " kind=" + r.Kind + " ref=" + r.Ref +
                " v" + r.Version + " digest=" + r.Digest + " path=" + r.Path);
        }
        lines.Add("source_digest=" + o.SourceDigest + " · base_digest=" + o.BaseDigest + " · render_digest=" + o.RenderDigest);
        return string.Join("\n", lines);
    }

    public static List<string> DiffLines(CardDiffView diff)
    {
        var lines = new List<string>();
        foreach (var o in diff.Added)
            lines.Add("[ADDED] + " + o.CardId + " · role=" + o.Role + " · ordinal=" + o.Ordinal);
        foreach (var o in diff.Removed)
            lines.Add("[REMOVED] - " + o.CardId + " · role=" + o.Role + " · ordinal=" + o.Ordinal);
        foreach (var o in diff.Changed)
        {
            var src = "";
            if (o.FirstSourceRef is { } r0) src = " · source=" + r0.SourceId + " · path=" + r0.Path;
            lines.Add("[CHANGED] ~ " + o.CardId + " · role=" + o.Role + " · before=" + o.Before.Title + " / " + o.Before.Body +
                " · after=" + o.After.Title + " / " + o.After.Body + " · before_digest=" + Short(o.BeforeDigest) +
                " · after_digest=" + Short(o.AfterDigest) + src);
        }
        var diffDigest = Short(diff.DiffDigest);
        lines.Add(CoreUxText.Format("UxCode_Card_DomainUnchangedLineFormat", diff.Summary.Unchanged, diffDigest));
        return lines;
    }

    public static string DiffStatus(CardDiffView diff)
    {
        var sm = diff.Summary;
        var diffDigest = Short(diff.DiffDigest);
        return CoreUxText.Format("UxCode_Card_DomainDiffStatusFormat", sm.Changed, sm.Added, sm.Removed, sm.Unchanged, diffDigest);
    }

    public static string WriteStatus(CardWriteView op, string okMessage) =>
        okMessage + " · changed=" + op.ChangedCount + " · added=" + op.AddedCount +
        " · removed=" + op.RemovedCount + " · untouched=" + op.Untouched +
        " · deck_digest=" + Short(op.DeckDigest) + (op.Already ? CoreUxText.Get("UxCode_Card_DomainAlreadySuffix") : "");
}
