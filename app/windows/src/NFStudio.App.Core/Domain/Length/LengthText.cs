namespace NFStudio.App.Core.Domain.Length;

/// <summary>A-02：LengthPage 旧展示文案逐字搬运（typed view 入，纯文本出，不依赖 UI）。
/// I-02：用户可见文案迁入 Strings/{zh-CN,en-US}/Resources.resw，经 CoreUxText 读取。</summary>
public static class LengthText
{
    public static string Icon(string status) => status switch
    {
        "over" => CoreUxText.Get("UxCode_Length_IconOver"),
        "under" => CoreUxText.Get("UxCode_Length_IconUnder"),
        "unknown" => CoreUxText.Get("UxCode_Length_IconUnknown"),
        "ok" => "✓ OK",
        _ => "— N/A",
    };

    public static string Label(string unit) => unit == "chars" ? CoreUxText.Get("UxCode_Length_UnitChars")
        : (unit == "words" ? CoreUxText.Get("UxCode_Length_UnitWords") : unit);

    public static string Budget(LengthBudgetView b)
    {
        var parts = new List<string>
        {
            "budget_id=" + b.Id,
            "budget_digest=" + b.BudgetDigest,
            "units: chars=unicode_scalar_lf / words=whitespace_tokens / tokens=ascii_runs_cjk_v1",
        };
        foreach (var s in b.Slots)
            parts.Add(s.SectionId.Length > 0
                ? CoreUxText.Format("UxCode_Length_BudgetSlotWithSectionFormat", s.SlotId, s.SectionId,
                    s.Min.Length > 0 ? s.Min : "-", s.Max.Length > 0 ? s.Max : "-", s.Unit)
                : CoreUxText.Format("UxCode_Length_BudgetSlotFormat", s.SlotId,
                    s.Min.Length > 0 ? s.Min : "-", s.Max.Length > 0 ? s.Max : "-", s.Unit));
        foreach (var s in b.Sections)
            parts.Add(CoreUxText.Format("UxCode_Length_BudgetSectionFormat", s.SectionId, s.Min, s.Max, s.Unit));
        foreach (var t in b.Totals)
            parts.Add(CoreUxText.Format("UxCode_Length_BudgetTotalFormat", t.Min, t.Max, t.Unit));
        if (b.HasNoBudget)
            parts.Add(CoreUxText.Get("UxCode_Length_BudgetNoBudget"));
        return string.Join(" · ", parts);
    }

    public static string Summary(LengthCheckReportView r)
    {
        var sm = r.Summary;
        return "state=" + r.State + " · applicable=" + r.Applicable + " · ok=" + sm.Ok
            + " over=" + sm.Over + " under=" + sm.Under + " unknown=" + sm.Unknown
            + " total=" + sm.Total + " · check_digest=" + r.CheckDigest + " · budget_digest=" + r.BudgetDigest;
    }

    public static string ItemLine(int index, LengthItemView it) =>
        CoreUxText.Format("UxCode_Length_ItemLineFormat",
            index, Icon(it.Status), it.Kind, it.Id,
            it.HasUsed ? it.Used : CoreUxText.Get("UxCode_Length_MissingContent"), it.Unit,
            it.HasMin ? it.Min : "-", it.HasMax ? it.Max : "-",
            it.HasRemaining ? it.Remaining : "-", it.OverBy, it.UnderBy, it.Path, it.Fix);

    public static string Usage(LengthCheckReportView r)
    {
        var usage = new List<string>();
        foreach (var it in r.Items)
        {
            if (it.Kind != "slot") continue;
            var unit = it.Unit;
            var used = it.HasUsed ? it.Used : CoreUxText.Get("UxCode_Length_MissingContent");
            var max = it.HasMax ? it.Max : CoreUxText.Get("UxCode_Length_NoUpperLimit");
            var min = it.HasMin ? it.Min : CoreUxText.Get("UxCode_Length_NoLowerLimit");
            var remaining = it.HasRemaining ? it.Remaining : "-";
            var piece = CoreUxText.Format("UxCode_Length_UsagePieceFormat", it.SlotId, unit, used, max, remaining, min);
            if (it.Status == "over") piece += CoreUxText.Format("UxCode_Length_UsageOverSuffixFormat", it.OverBy, Label(unit));
            if (it.Status == "under") piece += CoreUxText.Format("UxCode_Length_UsageUnderSuffixFormat", it.UnderBy, Label(unit));
            if (it.Status == "unknown") piece += CoreUxText.Get("UxCode_Length_UsageUnknownSuffix");
            usage.Add(piece);
        }
        if (r.State == "na")
            return CoreUxText.Get("UxCode_Length_UsageNoBudget");
        if (usage.Count > 0)
            return CoreUxText.Format("UxCode_Length_UsageStateFormat", r.State,
                string.Join(CoreUxText.Get("UxCode_Length_UsageJoiner"), usage));
        return CoreUxText.Format("UxCode_Length_UsageStateFormat", r.State,
            "ok=" + r.Summary.Ok + " over=" + r.Summary.Over
            + " under=" + r.Summary.Under + " unknown=" + r.Summary.Unknown);
    }

    public static string IssueLine(LengthIssueView isu) =>
        CoreUxText.Format("UxCode_Length_IssueLineFormat", isu.Code, isu.Kind, isu.Id, isu.Message, isu.Path, isu.Fix);

    public static string Over(LengthCheckReportView r)
    {
        if (r.State == "na") return CoreUxText.Get("UxCode_Length_OverNoBudget");
        if (r.Issues.Count == 0) return CoreUxText.Get("UxCode_Length_OverNone");
        return string.Join("\n", r.Issues.Select(IssueLine));
    }

    public static string Detail(LengthItemView it) =>
        CoreUxText.Format("UxCode_Length_DetailFormat",
            Icon(it.Status), it.Kind, it.Id, it.SlotId, it.SectionId, it.Path, it.Unit,
            it.Used, it.Min, it.Max, it.Remaining, it.OverBy, it.UnderBy, it.Fix);

    public static string StatusAfterCheck(string state)
    {
        if (state == "violations") return CoreUxText.Get("UxCode_Length_StatusAfterCheckViolations");
        if (state == "unknown") return CoreUxText.Get("UxCode_Length_StatusAfterCheckUnknown");
        if (state == "na") return CoreUxText.Get("UxCode_Length_StatusAfterCheckNa");
        return CoreUxText.Get("UxCode_Length_StatusAfterCheckOk");
    }

    public static string Preflight(LengthCheckReportView r)
    {
        var state = r.State;
        var sm = r.Summary;
        string verdict;
        if (state == "violations")
            verdict = CoreUxText.Format("UxCode_Length_PreflightViolationsFormat", sm.Violations);
        else if (state == "unknown")
            verdict = CoreUxText.Format("UxCode_Length_PreflightUnknownFormat", sm.Unknown);
        else if (state == "na")
            verdict = CoreUxText.Get("UxCode_Length_PreflightNa");
        else
            verdict = CoreUxText.Format("UxCode_Length_PreflightPassFormat", sm.Ok);
        var first = "";
        if (r.Issues.Count > 0)
        {
            var i0 = r.Issues[0];
            first = CoreUxText.Format("UxCode_Length_PreflightFirstIssueFormat", i0.Code, i0.Message, i0.Path);
        }
        return CoreUxText.Format("UxCode_Length_PreflightFormat", state, verdict, first, r.CheckDigest);
    }

    public static string PreflightStatus(LengthCheckReportView r) =>
        CoreUxText.Format("UxCode_Length_PreflightStatusFormat", r.State);

    public static string SavedTemplateBudget(LengthOperationView op, string slotId, string unit) =>
        CoreUxText.Format("UxCode_Length_SavedTemplateBudgetFormat", slotId, unit,
            op.BudgetDigest, op.ChangedSlotsJson, op.TemplatePath, op.BeforeDigest, op.AfterDigest, op.Already);

    public static string SavedPreset(LengthOperationView op) =>
        CoreUxText.Format("UxCode_Length_SavedPresetFormat", op.BudgetId, op.BudgetDigest, op.Path, op.Already);
}
