using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Length;

/// <summary>A-02：核心响应 -> typed view 的边界解析（预算 / 检查报告 / 写回执）。
/// 结果不是对象或 schema 不符时返回 null，由页面沿用旧 Err 文案；非对象数组条目按旧展示跳过。</summary>
public static class LengthParser
{
    public static LengthBudgetView? Budget(CoreResponse response)
    {
        var root = LengthJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        if (LengthJson.Text(r, "schema") != "nf-length-budget/1") return null;
        return new LengthBudgetView
        {
            Id = LengthJson.Text(r, "id"),
            BudgetDigest = LengthJson.Text(r, "budget_digest"),
            Slots = BudgetSlots(r),
            Sections = BudgetSections(r),
            Totals = BudgetTotals(r),
            HasNoBudget = LengthJson.IsEmptyArray(r, "slots")
                && LengthJson.IsEmptyArray(r, "sections")
                && LengthJson.IsEmptyArray(r, "totals"),
        };
    }

    private static List<LengthBudgetSlotView> BudgetSlots(JsonElement r)
    {
        var list = new List<LengthBudgetSlotView>();
        foreach (var s in LengthJson.ObjectItems(r, "slots"))
        {
            list.Add(new LengthBudgetSlotView
            {
                SlotId = LengthJson.Text(s, "slot_id"),
                SectionId = LengthJson.Text(s, "section_id"),
                Min = LengthJson.Text(s, "min"),
                Max = LengthJson.Text(s, "max"),
                Unit = LengthJson.Text(s, "unit"),
            });
        }
        return list;
    }

    private static List<LengthBudgetSectionView> BudgetSections(JsonElement r)
    {
        var list = new List<LengthBudgetSectionView>();
        foreach (var s in LengthJson.ObjectItems(r, "sections"))
        {
            list.Add(new LengthBudgetSectionView
            {
                SectionId = LengthJson.Text(s, "section_id"),
                Min = LengthJson.Text(s, "min"),
                Max = LengthJson.Text(s, "max"),
                Unit = LengthJson.Text(s, "unit"),
            });
        }
        return list;
    }

    private static List<LengthBudgetTotalView> BudgetTotals(JsonElement r)
    {
        var list = new List<LengthBudgetTotalView>();
        foreach (var t in LengthJson.ObjectItems(r, "totals"))
        {
            list.Add(new LengthBudgetTotalView
            {
                Min = LengthJson.Text(t, "min"),
                Max = LengthJson.Text(t, "max"),
                Unit = LengthJson.Text(t, "unit"),
            });
        }
        return list;
    }

    public static LengthCheckReportView? Report(CoreResponse response)
    {
        var root = LengthJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        if (LengthJson.Text(r, "schema") != "nf-length-check/1") return null;
        return new LengthCheckReportView
        {
            State = LengthJson.Text(r, "state"),
            Applicable = LengthJson.Text(r, "applicable"),
            CheckDigest = LengthJson.Text(r, "check_digest"),
            BudgetDigest = LengthJson.Text(r, "budget_digest"),
            Summary = SummaryView(LengthJson.Object(r, "summary")),
            Items = Items(r),
            Issues = Issues(r),
        };
    }

    private static LengthSummaryView SummaryView(JsonElement? sm) => new()
    {
        Ok = LengthJson.Text(sm, "ok"),
        Over = LengthJson.Text(sm, "over"),
        Under = LengthJson.Text(sm, "under"),
        Unknown = LengthJson.Text(sm, "unknown"),
        Total = LengthJson.Text(sm, "total"),
        Violations = LengthJson.Text(sm, "violations"),
        Applicable = LengthJson.Text(sm, "applicable"),
    };

    private static List<LengthItemView> Items(JsonElement r)
    {
        var list = new List<LengthItemView>();
        foreach (var it in LengthJson.ObjectItems(r, "items"))
        {
            list.Add(new LengthItemView
            {
                Status = LengthJson.Text(it, "status"),
                Kind = LengthJson.Text(it, "kind"),
                Id = LengthJson.Text(it, "id"),
                SlotId = LengthJson.Text(it, "slot_id"),
                SectionId = LengthJson.Text(it, "section_id"),
                Path = LengthJson.Text(it, "path"),
                Unit = LengthJson.Text(it, "unit"),
                Used = LengthJson.Text(it, "used"),
                Min = LengthJson.Text(it, "min"),
                Max = LengthJson.Text(it, "max"),
                Remaining = LengthJson.Text(it, "remaining"),
                OverBy = LengthJson.Text(it, "over_by"),
                UnderBy = LengthJson.Text(it, "under_by"),
                Fix = LengthJson.Text(it, "fix"),
                HasUsed = LengthJson.HasValue(it, "used"),
                HasMin = LengthJson.HasValue(it, "min"),
                HasMax = LengthJson.HasValue(it, "max"),
                HasRemaining = LengthJson.HasValue(it, "remaining"),
                HasSlotId = LengthJson.HasValue(it, "slot_id"),
            });
        }
        return list;
    }

    private static List<LengthIssueView> Issues(JsonElement r)
    {
        var list = new List<LengthIssueView>();
        foreach (var isu in LengthJson.ObjectItems(r, "issues"))
        {
            list.Add(new LengthIssueView
            {
                Code = LengthJson.Text(isu, "code"),
                Kind = LengthJson.Text(isu, "kind"),
                Id = LengthJson.Text(isu, "id"),
                Message = LengthJson.Text(isu, "message"),
                Path = LengthJson.Text(isu, "path"),
                Fix = LengthJson.Text(isu, "fix"),
            });
        }
        return list;
    }

    public static LengthOperationView? Operation(CoreResponse response)
    {
        var root = LengthJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new LengthOperationView
        {
            Ok = LengthJson.Truth(r, "ok"),
            BudgetId = LengthJson.Text(r, "budget_id"),
            BudgetDigest = LengthJson.Text(r, "budget_digest"),
            Path = LengthJson.Text(r, "path"),
            TemplatePath = LengthJson.Text(r, "template_path"),
            BeforeDigest = LengthJson.Text(r, "before_digest"),
            AfterDigest = LengthJson.Text(r, "after_digest"),
            Already = LengthJson.Text(r, "already"),
            ChangedSlotsJson = LengthJson.Raw(LengthJson.Property(r, "changed_slots"), "[]"),
        };
    }
}
