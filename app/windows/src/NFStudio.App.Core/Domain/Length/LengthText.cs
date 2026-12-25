namespace NFStudio.App.Core.Domain.Length;

/// <summary>A-02：LengthPage 旧展示文案逐字搬运（typed view 入，纯文本出，不依赖 UI）。</summary>
public static class LengthText
{
    public static string Icon(string status) => status switch
    {
        "over" => "▲ OVER（超限）",
        "under" => "▼ UNDER（不足）",
        "unknown" => "？UNKNOWN（缺内容）",
        "ok" => "✓ OK",
        _ => "— N/A",
    };

    public static string Label(string unit) => unit == "chars" ? "字" : (unit == "words" ? "词" : unit);

    public static string Budget(LengthBudgetView b)
    {
        var parts = new List<string>
        {
            "budget_id=" + b.Id,
            "budget_digest=" + b.BudgetDigest,
            "units: chars=unicode_scalar_lf / words=whitespace_tokens / tokens=ascii_runs_cjk_v1",
        };
        foreach (var s in b.Slots)
            parts.Add("槽位 " + s.SlotId + (s.SectionId.Length > 0 ? "（" + s.SectionId + "）" : "")
                + " " + (s.Min.Length > 0 ? s.Min : "-") + "–" + (s.Max.Length > 0 ? s.Max : "-") + " " + s.Unit);
        foreach (var s in b.Sections)
            parts.Add("章节 " + s.SectionId + " " + s.Min + "–" + s.Max + " " + s.Unit);
        foreach (var t in b.Totals)
            parts.Add("全篇 " + t.Min + "–" + t.Max + " " + t.Unit);
        if (b.HasNoBudget)
            parts.Add("无预算（n/a）：未声明任何长度约束；不是通过。");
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
        index + "｜" + Icon(it.Status) + " · " + it.Kind + " " + it.Id
        + " · used=" + (it.HasUsed ? it.Used : "缺内容") + " " + it.Unit
        + " · min=" + (it.HasMin ? it.Min : "-") + " max=" + (it.HasMax ? it.Max : "-")
        + " · remaining=" + (it.HasRemaining ? it.Remaining : "-")
        + " · over_by=" + it.OverBy + " under_by=" + it.UnderBy
        + " · path=" + it.Path + " · 修复：" + it.Fix;

    public static string Usage(LengthCheckReportView r)
    {
        var usage = new List<string>();
        foreach (var it in r.Items)
        {
            if (it.Kind != "slot") continue;
            var unit = it.Unit;
            var used = it.HasUsed ? it.Used : "缺内容";
            var max = it.HasMax ? it.Max : "无上限";
            var min = it.HasMin ? it.Min : "无下限";
            var remaining = it.HasRemaining ? it.Remaining : "-";
            var piece = it.SlotId + "（" + unit + "）已用 " + used + " / 上限 " + max + " · 剩余 " + remaining
                + "（下限 " + min + "）";
            if (it.Status == "over") piece += " · 超 " + it.OverBy + " " + Label(unit);
            if (it.Status == "under") piece += " · 还差 " + it.UnderBy + " " + Label(unit);
            if (it.Status == "unknown") piece += " · 缺内容 unknown（不等于 ok）";
            usage.Add(piece);
        }
        if (r.State == "na")
            return "无预算（n/a）：未声明长度约束，不显示绿色通过，也不误拦预检。";
        if (usage.Count > 0)
            return "实时用量[" + r.State + "]：" + string.Join("；", usage);
        return "实时用量[" + r.State + "]：ok=" + r.Summary.Ok + " over=" + r.Summary.Over
            + " under=" + r.Summary.Under + " unknown=" + r.Summary.Unknown;
    }

    public static string IssueLine(LengthIssueView isu) =>
        "[" + isu.Code + "] " + isu.Kind + " " + isu.Id + " · " + isu.Message
        + " · path=" + isu.Path + " · 修复：" + isu.Fix;

    public static string Over(LengthCheckReportView r)
    {
        if (r.State == "na") return "无预算（n/a）：没有可超限/不足的约束。";
        if (r.Issues.Count == 0) return "无超限/不足/缺内容。";
        return string.Join("\n", r.Issues.Select(IssueLine));
    }

    public static string Detail(LengthItemView it) =>
        Icon(it.Status) + " · kind=" + it.Kind + " · id=" + it.Id
        + " · slot_id=" + it.SlotId + " · section_id=" + it.SectionId
        + " · path=" + it.Path + " · unit=" + it.Unit
        + " · used=" + it.Used + " min=" + it.Min + " max=" + it.Max
        + " · remaining=" + it.Remaining + " · over_by=" + it.OverBy + " under_by=" + it.UnderBy
        + " · 修复：" + it.Fix;

    public static string StatusAfterCheck(string state)
    {
        if (state == "violations") return "检查完成（只读）：有超限/不足（预检会阻断）——按每项修复调整内容或预算，不自动截断原文。";
        if (state == "unknown") return "检查完成（只读）：有预算槽位缺内容（unknown 不等于 ok，预检会阻断）。";
        if (state == "na") return "检查完成（只读）：无预算 n/a（不冒充通过，不误拦）。";
        return "检查完成（只读）：全部长度预算满足。";
    }

    public static string Preflight(LengthCheckReportView r)
    {
        var state = r.State;
        var sm = r.Summary;
        string verdict;
        if (state == "violations")
            verdict = "阻断（blocking=true）：有 " + sm.Violations + " 项超限/不足；按 path/slot_id 定位修复后再预检。";
        else if (state == "unknown")
            verdict = "阻断（blocking=true）：有 " + sm.Unknown + " 项缺内容 unknown（不等于 ok）；补内容后再预检。";
        else if (state == "na")
            verdict = "n/a：未声明长度预算，不误拦预检（无预算不冒充通过）。";
        else
            verdict = "通过：全部长度预算满足（ok=" + sm.Ok + "）。";
        var first = "";
        if (r.Issues.Count > 0)
        {
            var i0 = r.Issues[0];
            first = " · 首项：[" + i0.Code + "] " + i0.Message + " · path=" + i0.Path;
        }
        return "长度预检：state=" + state + " · " + verdict + first + " · check_digest=" + r.CheckDigest;
    }

    public static string PreflightStatus(LengthCheckReportView r) =>
        "长度预检完成（只读）：state=" + r.State + "；与 nf order can-build --length 同一判定口径。";

    public static string SavedTemplateBudget(LengthOperationView op, string slotId, string unit) =>
        "模板预算已写（需确认通过）：slot=" + slotId + " unit=" + unit
        + " · budget_digest=" + op.BudgetDigest + " · changed_slots=" + op.ChangedSlotsJson
        + " · template_path=" + op.TemplatePath + " · before=" + op.BeforeDigest + " → after=" + op.AfterDigest
        + " · already=" + op.Already + "。槽位正文与其他字段未改。";

    public static string SavedPreset(LengthOperationView op) =>
        "预算已保存到数据根（需确认通过）：" + op.BudgetId + " · budget_digest=" + op.BudgetDigest
        + " · path=" + op.Path + " · already=" + op.Already;
}
