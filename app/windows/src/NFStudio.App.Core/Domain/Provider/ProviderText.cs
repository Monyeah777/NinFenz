using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.Provider;

/// <summary>A-02：ProviderPage 旧展示文案的逐字搬运；只拼 typed view，不接触 JSON。</summary>
public static class ProviderText
{
    private static string Arr(IReadOnlyList<string> items) => "[" + string.Join(", ", items) + "]";

    public static string Card(ProviderCardView c, bool prefix = false)
    {
        var kind = c.Kind.ToUpperInvariant();
        var cost = c.Cost;
        var stats = c.Stats;
        return (prefix ? "[" + kind + "] " : "") + "provider 能力卡 " + c.Id + " · " + c.Name +
            " · kind=" + c.Kind + "（" + (kind == "LOCAL" ? "本地" : "在线") + "）· version=" + c.Version +
            "\n  provider_digest=" + c.ProviderDigest +
            "\n  capabilities=" + Arr(c.Capabilities) + " · context_limit=" + c.ContextLimit + " tokens" +
            "\n  cost=" + (cost?.Amount ?? "") + " " + (cost?.Unit ?? "") + " · privacy_level=" + c.PrivacyLevel +
            " · offline=" + c.Offline + " · availability=" + c.Availability +
            "\n  limits=" + Arr(c.Limits) +
            "\n  stats={\"latency_ms_p50\":" + (stats?.LatencyMsP50 ?? "") +
            ",\"throughput_tokens_per_second\":" + (stats?.ThroughputTokensPerSecond ?? "") +
            ",\"max_output_tokens\":" + (stats?.MaxOutputTokens ?? "") + "}";
    }

    public static string ListLine(ProviderCardView p)
    {
        var cost = p.Cost;
        return "[" + p.Kind.ToUpperInvariant() + "] " + p.Id + " · " + p.Name +
            " · v" + p.Version + " · caps=" + Arr(p.Capabilities) + " · ctx=" + p.ContextLimit +
            " · cost=" + (cost?.Amount ?? "") + " " + (cost?.Unit ?? "") + " · privacy=" + p.PrivacyLevel +
            " · offline=" + p.Offline + " · availability=" + p.Availability +
            " · digest=" + p.ProviderDigest;
    }

    public static string InvalidLine(ProviderInvalidView i) =>
        "[INVALID] " + i.ProviderId + " · " + i.Path + " · " + i.Code + ": " + i.Message + " · fix: " + i.Fix;

    public static string PlanInvalidLine(ProviderInvalidView i) =>
        "[INVALID] " + i.Path + " · " + i.Code + ": " + i.Message + " · fix: " + i.Fix;

    public static string ListSummary(ProviderListView r)
    {
        var lines = new List<string>
        {
            "provider 能力卡共 " + r.Count + " 张（local=" + r.LocalCount + " / online=" + r.OnlineCount +
            "）· invalid=" + r.InvalidCount + " · list_digest=" + r.ListDigest
        };
        foreach (var i in r.Invalid) lines.Add(InvalidLine(i));
        return string.Join("\n", lines);
    }

    public static string ValidateHeader(ProviderValidateView r) =>
        "能力卡校验 ok=" + r.Ok + " · source=" + r.Source + " · provider_digest=" + r.ProviderDigest +
        " · validate_digest=" + r.ValidateDigest;

    public static string IssueLine(ProviderIssueView i) =>
        "[" + i.Severity + "] " + i.Code + " @ " + i.Path + ": " + i.Message + " · fix: " + i.Fix;

    public static string CardSaved(ProviderCardView c) =>
        "能力卡已保存：<root>/provider-cards/" + c.Id + ".json · provider_digest=" + c.ProviderDigest +
        " · 同 id 改卡会生成新 digest（旧 route plan 复核→stale）；用 provider-card-list 刷新。";

    public static string PlanCounts(ProviderPlanView r) =>
        "候选 " + r.CandidateCount + "（LOCAL " + r.LocalCount + " / ONLINE " + r.OnlineCount +
        "）· 合格 eligible=" + r.EligibleCount + " · routable=" + r.Routable + " · blocked=" + r.Blocked +
        " · 全部本地与在线 provider 都列在候选表（不合格也列出）";

    public static string Chosen(ProviderPlanView r)
    {
        var chosen = r.Chosen;
        if (chosen is null)
            return "chosen = null（没有 provider 被选中；不静默 fallback；原因见缺项/无效卡：" + r.Summary + "）";
        return "chosen = " + chosen.ProviderId + " · " + chosen.Name + " · [" + chosen.Kind.ToUpperInvariant() +
            "] · score=" + chosen.Score + " · provider_digest=" + chosen.ProviderDigest;
    }

    public static string PlanDigest(ProviderPlanView r) =>
        "route plan " + r.Id + " · plan_digest=" + r.PlanDigest + " · scoring=" + r.Scoring +
        " · catalog_digest=" + r.CatalogDigest + " · needs_digest=" + r.NeedsDigest +
        "\n  source=" + r.SourceJson + "\n  needs=" + r.NeedsJson +
        "\n  summary: " + r.Summary;

    public static string CandidateLine(ProviderCandidateView c)
    {
        var cost = c.Cost;
        return "[" + c.Kind.ToUpperInvariant() + "] " + c.ProviderId + " · " + c.Name +
            " · eligible=" + c.Eligible + " · chosen=" + c.Chosen + " · score=" + c.Score +
            " · caps=" + Arr(c.Capabilities) + " · ctx=" + c.ContextLimit + " · cost=" + (cost?.Amount ?? "") +
            " · privacy=" + c.PrivacyLevel + " · offline=" + c.Offline + " · availability=" + c.Availability;
    }

    public static string MissingLine(ProviderCandidateView c, ProviderRequirementView m) =>
        "MISSING " + c.ProviderId + " [" + c.Kind.ToUpperInvariant() + "]" +
        " · need=" + m.Need + " value=" + m.Value + " required=" + m.Required +
        " actual=" + m.Actual + " · " + m.Message;

    public static string PlanSaved(ProviderPlanView r) =>
        "路线计划已保存：<root>/route-plans/" + r.Id + ".json（同 id 同 digest 幂等；被改拒覆盖）";

    public static string PlanRowLine(ProviderPlanRowView p) =>
        p.Id + " · plan_digest=" + p.PlanDigest + " · chosen=" + (p.ChosenProviderIdPresent ? p.ChosenProviderId : "null") +
        " · candidates=" + p.CandidateCount + " · eligible=" + p.EligibleCount +
        " · routable=" + p.Routable + " · blocked=" + p.Blocked + " · needs_digest=" + p.NeedsDigest;

    public static string PlanListSummary(ProviderPlanListView r) =>
        "路线计划 " + r.Count + " 个 · invalid " + r.InvalidCount + " · list_digest=" + r.ListDigest;

    public static string CandidateDetail(ProviderCandidateView c)
    {
        var lines = new List<string>
        {
            "[" + c.Kind.ToUpperInvariant() + "] " + c.ProviderId + " · eligible=" + c.Eligible + " · chosen=" + c.Chosen +
            " · score=" + c.Score + " · provider_digest=" + c.ProviderDigest,
            "  why: " + c.Why,
            "  capabilities=" + Arr(c.Capabilities) + " · context_limit=" + c.ContextLimit + " · privacy_level=" + c.PrivacyLevel +
            " · offline=" + c.Offline + " · availability=" + c.Availability,
            "  limits=" + Arr(c.Limits),
            "  met:",
        };
        foreach (var m in c.Met)
            lines.Add("    OK need=" + m.Need + " value=" + m.Value + " required=" + m.Required + " actual=" + m.Actual);
        lines.Add("  missing:");
        foreach (var m in c.Missing)
            lines.Add("    MISSING need=" + m.Need + " value=" + m.Value + " required=" + m.Required + " actual=" + m.Actual + " · " + m.Message);
        return string.Join("\n", lines);
    }

    public static string Verify(ProviderVerifyView r)
    {
        var lines = new List<string>
        {
            "复核 ok=" + r.Ok + " · source=" + r.Source + " · plan_id=" + r.PlanId +
            "\n  plan_digest=" + r.PlanDigest + " · recomputed_plan_digest=" + r.RecomputedPlanDigest +
            "\n  current_catalog_digest=" + r.CurrentCatalogDigest + " · stale=" + r.Stale + " · verify_digest=" + r.VerifyDigest
        };
        foreach (var i in r.Issues) lines.Add(IssueLine(i));
        return string.Join("\n", lines);
    }

    public static string AttachSummary(ProviderAttachView r) =>
        "provider_needs 已挂接：target=" + r.TargetKind + " " + r.PreviousTargetId + " -> " + r.TargetId +
        " · already=" + r.Already + " · changed=" + r.Changed +
        "\n  provider_needs=" + r.ProviderNeedsJson +
        "\n  needs_digest=" + r.NeedsDigest + " · target_path=" + r.TargetPath + " · target_digest=" + r.TargetDigest +
        "\n  receipt_digest=" + r.ReceiptDigest + " · by=" + r.By + " at=" + r.At + " reason=" + r.Reason +
        "\n  换 provider 不改 provider_needs / task 合同摘要 / recipe 做法；更新能力卡后请重新 route plan。";
}
