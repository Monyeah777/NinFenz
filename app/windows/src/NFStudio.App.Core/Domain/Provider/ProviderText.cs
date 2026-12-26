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
        return (prefix ? "[" + kind + "] " : "") + CoreUxText.Format("UxCode_Provider_CardHeaderFormat",
            c.Id, c.Name, c.Kind, kind == "LOCAL" ? CoreUxText.Get("UxCode_Provider_KindLocal") : CoreUxText.Get("UxCode_Provider_KindOnline"), c.Version,
            c.ProviderDigest, Arr(c.Capabilities), c.ContextLimit, cost?.Amount ?? "", cost?.Unit ?? "",
            c.PrivacyLevel, c.Offline, c.Availability, Arr(c.Limits)) +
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
            CoreUxText.Format("UxCode_Provider_ListSummaryFormat",
                r.Count, r.LocalCount, r.OnlineCount, r.InvalidCount, r.ListDigest)
        };
        foreach (var i in r.Invalid) lines.Add(InvalidLine(i));
        return string.Join("\n", lines);
    }

    public static string ValidateHeader(ProviderValidateView r) =>
        CoreUxText.Format("UxCode_Provider_ValidateHeaderFormat", r.Ok, r.Source, r.ProviderDigest, r.ValidateDigest);

    public static string IssueLine(ProviderIssueView i) =>
        "[" + i.Severity + "] " + i.Code + " @ " + i.Path + ": " + i.Message + " · fix: " + i.Fix;

    public static string CardSaved(ProviderCardView c) =>
        CoreUxText.Format("UxCode_Provider_CardSavedFormat", c.Id, c.ProviderDigest);

    public static string PlanCounts(ProviderPlanView r) =>
        CoreUxText.Format("UxCode_Provider_PlanCountsFormat",
            r.CandidateCount, r.LocalCount, r.OnlineCount, r.EligibleCount, r.Routable, r.Blocked);

    public static string Chosen(ProviderPlanView r)
    {
        var chosen = r.Chosen;
        if (chosen is null)
            return CoreUxText.Format("UxCode_Provider_ChosenNullFormat", r.Summary);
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
        CoreUxText.Format("UxCode_Provider_PlanSavedFormat", r.Id);

    public static string PlanRowLine(ProviderPlanRowView p) =>
        p.Id + " · plan_digest=" + p.PlanDigest + " · chosen=" + (p.ChosenProviderIdPresent ? p.ChosenProviderId : "null") +
        " · candidates=" + p.CandidateCount + " · eligible=" + p.EligibleCount +
        " · routable=" + p.Routable + " · blocked=" + p.Blocked + " · needs_digest=" + p.NeedsDigest;

    public static string PlanListSummary(ProviderPlanListView r) =>
        CoreUxText.Format("UxCode_Provider_PlanListSummaryFormat", r.Count, r.InvalidCount, r.ListDigest);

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
            CoreUxText.Format("UxCode_Provider_VerifyHeaderFormat", r.Ok, r.Source, r.PlanId) +
            "\n  plan_digest=" + r.PlanDigest + " · recomputed_plan_digest=" + r.RecomputedPlanDigest +
            "\n  current_catalog_digest=" + r.CurrentCatalogDigest + " · stale=" + r.Stale + " · verify_digest=" + r.VerifyDigest
        };
        foreach (var i in r.Issues) lines.Add(IssueLine(i));
        return string.Join("\n", lines);
    }

    public static string AttachSummary(ProviderAttachView r) =>
        CoreUxText.Format("UxCode_Provider_AttachHeaderFormat",
            r.TargetKind, r.PreviousTargetId, r.TargetId, r.Already, r.Changed) +
        "\n  provider_needs=" + r.ProviderNeedsJson +
        "\n  needs_digest=" + r.NeedsDigest + " · target_path=" + r.TargetPath + " · target_digest=" + r.TargetDigest +
        "\n  receipt_digest=" + r.ReceiptDigest + " · by=" + r.By + " at=" + r.At + " reason=" + r.Reason +
        CoreUxText.Get("UxCode_Provider_AttachFooter");
}
