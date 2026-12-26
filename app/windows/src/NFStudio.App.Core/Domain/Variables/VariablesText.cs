namespace NFStudio.App.Core.Domain.Variables;

/// <summary>A-02：VariablesPage 的旧展示/状态文案逐字搬运到 typed 边界（页面不再拼 JSON 文本）。
/// 所有行格式、空值空格、全角标点与旧页面一致。
/// P1-4：UI 文案经 CoreUxText 读 resw（zh-CN 逐字保留旧文案，en-US 英文）。</summary>
public static class VariablesPageText
{
    public static string UsedByText(VariableUsedByView e)
    {
        if (!e.IsObject) return "";
        var parts = new List<string>();
        if (e.Slot.Length > 0) parts.Add("slot=" + e.Slot);
        if (e.Path.Length > 0) parts.Add("path=" + e.Path);
        if (e.Artifact.Length > 0) parts.Add("artifact=" + e.Artifact);
        if (e.Anchor.Length > 0) parts.Add("anchor=" + e.Anchor);
        return parts.Count == 0 ? CoreUxText.Get("UxCode_Variables_NoLocator") : string.Join(" · ", parts);
    }

    public static VariableManifestDisplay Manifest(VariableManifestView m)
    {
        var lines = new List<string>
        {
            CoreUxText.Format("UxCode_Variables_ManifestHeaderFormat", m.Id, m.Schema, m.VariableCount),
        };
        var items = new List<string>();
        foreach (var v in m.Variables)
        {
            var extra = "";
            if (v.Timezone.Length > 0) extra += " · timezone=" + v.Timezone;
            if (v.Seed is not null) extra += " · seed=" + v.Seed;
            if (v.Draw is not null) extra += " · draw=" + v.Draw;
            if (v.Env.Length > 0) extra += " · env=" + v.Env;
            var one = v.Name + " = " + v.Value + " [" + v.Kind + " · frozen=" + v.Frozen +
                " · source=" + v.Source + extra + "]";
            lines.Add(one);
            items.Add(one);
            if (v.HasUsedBy)
            {
                if (v.UsedBy.Count == 0)
                    lines.Add(CoreUxText.Get("UxCode_Variables_UndeclaredUsedByNote"));
                foreach (var e in v.UsedBy)
                {
                    var u = CoreUxText.Format("UxCode_Variables_UsedByLineFormat", UsedByText(e));
                    lines.Add(u);
                    items.Add(u);
                }
            }
        }
        return new VariableManifestDisplay(string.Join("\n", lines), items);
    }

    public static string Digest(VariableManifestView m) =>
        CoreUxText.Format("UxCode_Variables_DigestFormat", m.VariablesDigest, m.Id, m.CapturedAt, m.Revision, m.Schema);

    public static string ResolveStatus(VariableManifestView m) =>
        CoreUxText.Format("UxCode_Variables_ResolveStatusFormat", m.Id);

    public static string ShowStatus() => CoreUxText.Get("UxCode_Variables_ShowStatus");

    public static string ListStatus() => CoreUxText.Get("UxCode_Variables_ListStatus");

    public static string Listing(VariableListView l)
    {
        var lines = new List<string>
        {
            CoreUxText.Format("UxCode_Variables_ListingHeaderFormat", l.Root, l.Count, l.ActiveId, l.ActiveValid, l.RunsCount),
        };
        foreach (var s in l.Snapshots)
        {
            lines.Add("[SNAPSHOT] " + s.Id + " · valid=" + s.Valid + " issues=" + s.IssuesCount +
                " · rev=" + s.Revision + " · frozen_all=" + s.FrozenAll +
                " · digest=" + s.VariablesDigest + " · " + s.Path);
        }
        foreach (var r in l.Runs)
        {
            lines.Add("[RUN] " + r.RunId + " · " + r.RunDir + " · has_runtime_variables=" + r.HasRuntimeVariables +
                " · valid=" + r.Valid + " · rv=" + r.VariablesId + " · digest=" + r.VariablesDigest);
        }
        foreach (var x in l.Invalid)
            lines.Add("[INVALID] " + x.Path + " · " + x.Code + " · " + x.Message);
        return string.Join("\n", lines);
    }

    public static string UsageStatus() => CoreUxText.Get("UxCode_Variables_UsageStatus");

    public static string Usage(VariableUsageView u)
    {
        var lines = new List<string>
        {
            CoreUxText.Format("UxCode_Variables_UsageHeaderFormat", u.Id, u.ArtifactChecked, u.Summary),
        };
        foreach (var l in u.Locations)
        {
            var state = !l.HasResolved ? CoreUxText.Get("UxCode_Variables_UsageStateUnverified")
                : (l.ResolvedIsTrue ? CoreUxText.Get("UxCode_Variables_UsageStateResolved") : CoreUxText.Get("UxCode_Variables_UsageStateUnresolved"));
            var where = "";
            AddWhere(ref where, "slot", l.Slot);
            AddWhere(ref where, "path", l.Path);
            AddWhere(ref where, "artifact", l.Artifact);
            AddWhere(ref where, "anchor", l.Anchor);
            var tail = "";
            if (l.Reason.Length > 0) tail += " · reason=" + l.Reason;
            if (l.ArtifactPath.Length > 0) tail += " · " + l.ArtifactPath;
            lines.Add(l.Variable + " = " + l.Value + " → " + where + "  " + state + tail);
        }
        if (lines.Count == 1) lines.Add(CoreUxText.Get("UxCode_Variables_UsageNoLocations"));
        return string.Join("\n", lines);
    }

    private static void AddWhere(ref string where, string key, string value)
    {
        if (value.Length == 0) return;
        where += (where.Length > 0 ? " · " : "") + key + "=" + value;
    }

    public static string AuditStatus(VariableAuditView a) =>
        CoreUxText.Format("UxCode_Variables_AuditStatusFormat", a.Verdict);

    public static string Audit(VariableAuditView a)
    {
        var s = a.Summary;
        var lines = new List<string>
        {
            CoreUxText.Format("UxCode_Variables_AuditHeaderFormat", a.Id, a.Verdict, a.RunDir,
                s.Artifacts, s.Occurrences, s.Reported, s.Unreported, s.Unresolved, s.DeclaredMissing),
        };
        foreach (var m in a.Matches)
        {
            lines.Add(m.Declared
                ? CoreUxText.Format("UxCode_Variables_AuditMatchDeclaredFormat", m.Variable, m.Artifact, m.Occurrences)
                : CoreUxText.Format("UxCode_Variables_AuditMatchUndeclaredFormat", m.Variable, m.Artifact, m.Occurrences));
        }
        foreach (var i in a.Issues)
            lines.Add(CoreUxText.Format("UxCode_Variables_AuditIssueFormat", i.Code, i.Message, i.Fix));
        if (a.Verdict == "not_checked")
            lines.Add(CoreUxText.Get("UxCode_Variables_AuditNotCheckedNote"));
        return string.Join("\n", lines);
    }

    public static string Receipt(VariableReceiptView r) =>
        CoreUxText.Format("UxCode_Variables_ReceiptFormat", r.Action, r.Id, r.Changed, r.Already, r.Revision, r.VariablesDigest,
            r.Changed == "false" ? CoreUxText.Get("UxCode_Variables_ReceiptUnchangedSuffix") : "");
}
