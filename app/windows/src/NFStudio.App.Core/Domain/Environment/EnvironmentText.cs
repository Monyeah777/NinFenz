namespace NFStudio.App.Core.Domain.Environment;

/// <summary>A-02：EnvironmentPage 的旧展示文案逐字搬运到 typed 边界（页面不再拼 JSON 文本）。
/// 归类（classification）文案因 v6_41 静态契约仍留在页面；其余行文案与状态文案在此。</summary>
public static class EnvironmentPageText
{
    /// <summary>旧 TagDiff：state == "diff" 才是 [DIFF]，其余（含缺失）是 [EQUAL]。</summary>
    public static string TagDiff(string state) => state == "diff" ? "[DIFF]" : "[EQUAL]";

    public static string Fingerprint(EnvironmentFingerprintView fp) =>
        "os=" + fp.OsFamily + " " + fp.OsVersion +
        " · arch=" + fp.Arch + " · core=" + fp.RuntimeCore +
        " · locale=" + fp.Locale + "（source=" + fp.LocaleSource + "）" +
        " · timezone=" + fp.Timezone + "（source=" + fp.TimezoneSource + "）" +
        " · overrides: locale=" + fp.OverrideLocale + " timezone=" + fp.OverrideTimezone + " source=" + fp.OverrideSource +
        " · fonts: available=" + fp.FontsAvailable + " returned=" + fp.FontsReturned + "/" + fp.FontsTotal +
        " limit=" + fp.FontsLimit + " truncated=" + fp.FontsTruncated + " source=" + fp.FontsSource +
        (string.IsNullOrWhiteSpace(fp.FontsReason) ? "" : " · reason=" + fp.FontsReason);

    public static string Digest(EnvironmentFingerprintView fp) =>
        "环境指纹 " + fp.Id + " · environment_digest=" + fp.EnvironmentDigest +
        " · captured_at=" + fp.CapturedAt + " · schema=" + fp.Schema;

    public static IReadOnlyList<string> FontLines(EnvironmentFingerprintView fp)
    {
        var lines = new List<string>();
        for (var i = 0; i < fp.Fonts.Count; i++)
        {
            if (i < 60) lines.Add(fp.Fonts[i].Name + " · source=" + fp.Fonts[i].Source);
        }
        if (fp.Fonts.Count > 60) lines.Add("…（仅显示前 60 / 共 " + fp.Fonts.Count + " 项；完整清单见 JSON）");
        if (lines.Count == 0) lines.Add("（空：字体目录不可读或未发现字体；见 fonts_info.available/reason）");
        return lines;
    }

    public static string Diff(EnvironmentDiffView d)
    {
        var lines = new List<string>
        {
            "环境差异 " + d.Id + " · equal=" + d.Equal + " · diff_digest=" + d.DiffDigest +
                " · old=" + d.OldId + " → new=" + d.NewId,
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
        lines.Add(tag + " 字体（" + names.Count + "）：" + string.Join(", ", names));
    }

    public static string DiffStatus(EnvironmentDiffView d) =>
        d.IsEqual ? "已对比：环境相同（equal=true）" : "已对比：环境有差异（见 [DIFF] 与字体变更）";

    public static string Listing(EnvironmentListView l)
    {
        var lines = new List<string>
        {
            "环境指纹清单（root=" + l.Root + "）：快照 " + l.Count + " 份 · runs " + l.RunsCount + " 个",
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
                lines.Add(key + ": （null：基线 run 未记录 environment）");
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
        if (dl.Count == 0) dl.Add("（无环境差异字段 / 基线无环境可比较）");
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
        "已覆盖重跑：" + rep.Classification + " · report=" + rep.Id + " · report_digest=" + rep.ReportDigest;

    public static string CaptureStatus(EnvironmentFingerprintView fp) =>
        "已采集环境指纹：" + fp.Id + "（若填了覆盖，已记入 overrides 并进 digest）";

    public static string Saved(EnvironmentSaveView s) =>
        "已保存：" + s.Path + "（already=" + s.Already + "，environment_digest=" + s.EnvironmentDigest + "）";

    public static string ShowStatus() => "已显示环境快照（摘要/id 复算自洽）";

    public static string ListStatus() => "已列出环境快照与运行环境";
}
