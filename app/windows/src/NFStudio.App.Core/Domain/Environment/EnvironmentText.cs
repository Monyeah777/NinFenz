namespace NFStudio.App.Core.Domain.Environment;

/// <summary>A-02：EnvironmentPage 的旧展示文案逐字搬运到 typed 边界（页面不再拼 JSON 文本）。
/// 归类（classification）文案因 v6_41 静态契约仍留在页面；其余行文案与状态文案在此。
/// P1-4：UI 文案经 CoreUxText 读 resw（zh-CN 逐字保留旧文案，en-US 英文）。</summary>
public static class EnvironmentPageText
{
    /// <summary>旧 TagDiff：state == "diff" 才是 [DIFF]，其余（含缺失）是 [EQUAL]。</summary>
    public static string TagDiff(string state) => state == "diff" ? "[DIFF]" : "[EQUAL]";

    public static string Fingerprint(EnvironmentFingerprintView fp) =>
        CoreUxText.Format("UxCode_Environment_FingerprintFormat",
            fp.OsFamily, fp.OsVersion, fp.Arch, fp.RuntimeCore,
            fp.Locale, fp.LocaleSource, fp.Timezone, fp.TimezoneSource,
            fp.OverrideLocale, fp.OverrideTimezone, fp.OverrideSource,
            fp.FontsAvailable, fp.FontsReturned, fp.FontsTotal, fp.FontsLimit,
            fp.FontsTruncated, fp.FontsSource) +
        (string.IsNullOrWhiteSpace(fp.FontsReason) ? "" : " · reason=" + fp.FontsReason);

    public static string Digest(EnvironmentFingerprintView fp) =>
        CoreUxText.Format("UxCode_Environment_DigestFormat", fp.Id, fp.EnvironmentDigest, fp.CapturedAt, fp.Schema);

    public static IReadOnlyList<string> FontLines(EnvironmentFingerprintView fp)
    {
        var lines = new List<string>();
        for (var i = 0; i < fp.Fonts.Count; i++)
        {
            if (i < 60) lines.Add(fp.Fonts[i].Name + " · source=" + fp.Fonts[i].Source);
        }
        if (fp.Fonts.Count > 60) lines.Add(CoreUxText.Format("UxCode_Environment_FontsTruncatedFormat", fp.Fonts.Count));
        if (lines.Count == 0) lines.Add(CoreUxText.Get("UxCode_Environment_FontsEmpty"));
        return lines;
    }

    public static string Diff(EnvironmentDiffView d)
    {
        var lines = new List<string>
        {
            CoreUxText.Format("UxCode_Environment_DiffHeaderFormat", d.Id, d.Equal, d.DiffDigest, d.OldId, d.NewId),
        };
        foreach (var f in d.Fields)
            lines.Add(TagDiff(f.State) + " " + f.Field + ": " + f.Old + " → " + f.New);
        AddFontLines(lines, "[ADDED]", d.FontsAdded);
        AddFontLines(lines, "[REMOVED]", d.FontsRemoved);
        AddFontLines(lines, "[CHANGED]", d.FontsChanged);
        if (d.Summary is { } sm)
        {
            lines.Add("summary: total=" + sm.Total + " equal=" + sm.Equal + " diff=" + sm.Diff +
                " state=" + sm.State + " changed_fields=" + sm.ChangedFields + " effective_changed_fields=" + sm.EffectiveChangedFields);
        }
        return string.Join("\n", lines);
    }

    private static void AddFontLines(List<string> lines, string tag, IReadOnlyList<string> names)
    {
        if (names.Count == 0) return;
        lines.Add(CoreUxText.Format("UxCode_Environment_FontDiffLineFormat", tag, names.Count, string.Join(", ", names)));
    }

    public static string DiffStatus(EnvironmentDiffView d) =>
        d.IsEqual ? CoreUxText.Get("UxCode_Environment_DiffEqualStatus") : CoreUxText.Get("UxCode_Environment_DiffDifferentStatus");

    public static string Listing(EnvironmentListView l)
    {
        var lines = new List<string>
        {
            CoreUxText.Format("UxCode_Environment_ListingHeaderFormat", l.Root, l.Count, l.RunsCount),
        };
        foreach (var s in l.Snapshots)
        {
            lines.Add("[SNAPSHOT] " + s.Id + " · valid=" + s.Valid + " issues=" + s.IssuesCount +
                " · os=" + s.Os + " arch=" + s.Arch + " core=" + s.Core +
                " · locale=" + s.Locale + " timezone=" + s.Timezone +
                " · fonts=" + s.FontsCount + " · digest=" + s.EnvironmentDigest + " · " + s.Path);
        }
        foreach (var r in l.Runs)
        {
            lines.Add("[RUN] " + r.RunId + " · " + r.RunDir + " · has_environment=" + r.HasEnvironment +
                " · valid=" + r.Valid + " · env=" + r.EnvironmentId + " · digest=" + r.EnvironmentDigest);
        }
        foreach (var x in l.Invalid)
            lines.Add("[INVALID] " + x.Path + " · " + x.Code + " · " + x.Message);
        return string.Join("\n", lines);
    }

    public static string Baseline(EnvironmentRebuildView rep)
    {
        var lines = new List<string>();
        foreach (var key in new[] { "baseline", "rebuild" })
        {
            var fp = key == "baseline" ? rep.Environment?.Baseline : rep.Environment?.Rebuild;
            if (fp is null)
            {
                lines.Add(CoreUxText.Format("UxCode_Environment_BaselineMissingFormat", key));
                continue;
            }
            lines.Add(key + ": " + fp.Id + " · digest=" + fp.EnvironmentDigest + " · locale=" + fp.Locale + " timezone=" + fp.Timezone +
                " · os=" + fp.OsFamily + " " + fp.OsVersion + " arch=" + fp.Arch + " core=" + fp.RuntimeCore +
                " · fonts=" + fp.FontsReturned + "/" + fp.FontsTotal +
                " · overrides(locale=" + fp.OverrideLocale + ", timezone=" + fp.OverrideTimezone + ", source=" + fp.OverrideSource + ")");
        }
        return string.Join("\n", lines);
    }

    public static string RebuildDiff(EnvironmentRebuildView rep)
    {
        var dl = new List<string>();
        if (rep.Environment?.Diff is { } diff)
        {
            foreach (var f in diff.Fields)
                if (f.State == "diff") dl.Add("[DIFF] " + f.Field + ": " + f.Old + " → " + f.New);
            dl.Add("diff_digest=" + diff.DiffDigest + " · summary=" + diff.SummaryText);
        }
        if (dl.Count == 0) dl.Add(CoreUxText.Get("UxCode_Environment_RebuildNoDiff"));
        return string.Join("\n", dl);
    }

    public static string Blockers(EnvironmentRebuildView rep)
    {
        var blockers = new List<string>();
        foreach (var b in rep.Blockers)
            blockers.Add("[" + b.Code + "] path=" + b.Path + " · " + b.Message + " · fix: " + b.Fix);
        return string.Join("\n", blockers);
    }

    public static string RebuildStatus(EnvironmentRebuildView rep) =>
        CoreUxText.Format("UxCode_Environment_RebuildStatusFormat", rep.Classification, rep.Id, rep.ReportDigest);

    public static string CaptureStatus(EnvironmentFingerprintView fp) =>
        CoreUxText.Format("UxCode_Environment_CaptureStatusFormat", fp.Id);

    public static string Saved(EnvironmentSaveView s) =>
        CoreUxText.Format("UxCode_Environment_SavedFormat", s.Path, s.Already, s.EnvironmentDigest);

    public static string ShowStatus() => CoreUxText.Get("UxCode_Environment_ShowStatus");

    public static string ListStatus() => CoreUxText.Get("UxCode_Environment_ListStatus");
}
