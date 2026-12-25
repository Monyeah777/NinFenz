using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Provider;

/// <summary>A-02：ProviderService 的 CoreResponse -> typed view 解析；Result 不是 JSON object 或核心报错时页面回退旧 Err 文案。</summary>
public static class ProviderParser
{
    public static ProviderListView? ListProviders(CoreResponse response)
    {
        var root = ProviderJson.Root(response);
        return root is null ? null : ParseList(root.Value);
    }

    public static ProviderCardView? ShowProvider(CoreResponse response)
    {
        var root = ProviderJson.Root(response);
        return root is null ? null : ParseCard(root.Value);
    }

    public static ProviderValidateView? ValidateCard(CoreResponse response)
    {
        var root = ProviderJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var issues = new List<ProviderIssueView>();
        foreach (var i in ProviderJson.ObjectItems(r, "issues")) issues.Add(ParseIssue(i));
        var card = ProviderJson.Object(r, "card");
        return new ProviderValidateView
        {
            Ok = ProviderJson.Text(r, "ok"),
            Source = ProviderJson.Text(r, "source"),
            ProviderDigest = ProviderJson.Text(r, "provider_digest"),
            ValidateDigest = ProviderJson.Text(r, "validate_digest"),
            Card = card is null ? null : ParseCard(card.Value),
            Issues = issues,
        };
    }

    public static ProviderCardView? SaveCard(CoreResponse response)
    {
        var root = ProviderJson.Root(response);
        return root is null ? null : ParseCard(root.Value);
    }

    public static ProviderPlanView? Plan(CoreResponse response)
    {
        var root = ProviderJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var candidates = new List<ProviderCandidateView>();
        foreach (var c in ProviderJson.ObjectItems(r, "candidates")) candidates.Add(ParseCandidate(c));
        var invalid = new List<ProviderInvalidView>();
        foreach (var i in ProviderJson.ObjectItems(r, "invalid_providers")) invalid.Add(ParseInvalid(i));
        var chosen = ProviderJson.Object(r, "chosen");
        return new ProviderPlanView
        {
            CandidateCount = ProviderJson.Text(r, "candidate_count"),
            LocalCount = ProviderJson.Text(r, "local_count"),
            OnlineCount = ProviderJson.Text(r, "online_count"),
            EligibleCount = ProviderJson.Text(r, "eligible_count"),
            Routable = ProviderJson.Text(r, "routable"),
            Blocked = ProviderJson.Text(r, "blocked"),
            Chosen = chosen is null ? null : ParseChosen(chosen.Value),
            Summary = ProviderJson.Text(r, "summary"),
            Id = ProviderJson.Text(r, "id"),
            PlanDigest = ProviderJson.Text(r, "plan_digest"),
            Scoring = ProviderJson.Text(r, "scoring"),
            CatalogDigest = ProviderJson.Text(r, "catalog_digest"),
            NeedsDigest = ProviderJson.Text(r, "needs_digest"),
            SourceJson = ProviderJson.TextOr(r, "source", "{}"),
            NeedsJson = ProviderJson.TextOr(r, "needs", "{}"),
            Candidates = candidates,
            InvalidProviders = invalid,
        };
    }

    public static ProviderPlanView? SavePlan(CoreResponse response) => Plan(response);

    public static ProviderPlanView? ShowPlan(CoreResponse response) => Plan(response);

    public static ProviderPlanListView? ListPlans(CoreResponse response)
    {
        var root = ProviderJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var plans = new List<ProviderPlanRowView>();
        foreach (var p in ProviderJson.ObjectItems(r, "plans")) plans.Add(ParsePlanRow(p));
        var invalid = new List<ProviderInvalidView>();
        foreach (var i in ProviderJson.ObjectItems(r, "invalid")) invalid.Add(ParseInvalid(i));
        return new ProviderPlanListView
        {
            Count = ProviderJson.Text(r, "count"),
            ListDigest = ProviderJson.Text(r, "list_digest"),
            InvalidCount = ProviderJson.ArrayCount(r, "invalid"),
            Plans = plans,
            Invalid = invalid,
        };
    }

    public static ProviderVerifyView? Verify(CoreResponse response)
    {
        var root = ProviderJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var issues = new List<ProviderIssueView>();
        foreach (var i in ProviderJson.ObjectItems(r, "issues")) issues.Add(ParseIssue(i));
        return new ProviderVerifyView
        {
            Ok = ProviderJson.Text(r, "ok"),
            Source = ProviderJson.Text(r, "source"),
            PlanId = ProviderJson.Text(r, "plan_id"),
            PlanDigest = ProviderJson.Text(r, "plan_digest"),
            RecomputedPlanDigest = ProviderJson.Text(r, "recomputed_plan_digest"),
            CurrentCatalogDigest = ProviderJson.Text(r, "current_catalog_digest"),
            Stale = ProviderJson.Text(r, "stale"),
            VerifyDigest = ProviderJson.Text(r, "verify_digest"),
            Issues = issues,
        };
    }

    public static ProviderAttachView? AttachNeeds(CoreResponse response)
    {
        var root = ProviderJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new ProviderAttachView
        {
            TargetKind = ProviderJson.Text(r, "target_kind"),
            PreviousTargetId = ProviderJson.Text(r, "previous_target_id"),
            TargetId = ProviderJson.Text(r, "target_id"),
            Already = ProviderJson.Text(r, "already"),
            Changed = ProviderJson.Text(r, "changed"),
            ProviderNeedsJson = ProviderJson.TextOr(r, "provider_needs", "{}"),
            NeedsDigest = ProviderJson.Text(r, "needs_digest"),
            TargetPath = ProviderJson.Text(r, "target_path"),
            TargetDigest = ProviderJson.Text(r, "target_digest"),
            ReceiptDigest = ProviderJson.Text(r, "receipt_digest"),
            By = ProviderJson.Text(r, "by"),
            At = ProviderJson.Text(r, "at"),
            Reason = ProviderJson.Text(r, "reason"),
        };
    }

    private static ProviderListView ParseList(JsonElement r)
    {
        var providers = new List<ProviderCardView>();
        foreach (var p in ProviderJson.ObjectItems(r, "providers")) providers.Add(ParseCard(p));
        var invalid = new List<ProviderInvalidView>();
        foreach (var i in ProviderJson.ObjectItems(r, "invalid")) invalid.Add(ParseInvalid(i));
        return new ProviderListView
        {
            Count = ProviderJson.Text(r, "count"),
            LocalCount = ProviderJson.Text(r, "local_count"),
            OnlineCount = ProviderJson.Text(r, "online_count"),
            ListDigest = ProviderJson.Text(r, "list_digest"),
            InvalidCount = ProviderJson.ArrayCount(r, "invalid"),
            Providers = providers,
            Invalid = invalid,
        };
    }

    private static ProviderCardView ParseCard(JsonElement c)
    {
        var cost = ProviderJson.Object(c, "cost");
        var stats = ProviderJson.Object(c, "stats");
        return new ProviderCardView
        {
            Id = ProviderJson.Text(c, "id"),
            Name = ProviderJson.Text(c, "name"),
            Kind = ProviderJson.Text(c, "kind"),
            Version = ProviderJson.Text(c, "version"),
            ProviderDigest = ProviderJson.Text(c, "provider_digest"),
            Capabilities = ProviderJson.TextItems(c, "capabilities"),
            ContextLimit = ProviderJson.Text(c, "context_limit"),
            Cost = cost is null ? null : new ProviderCostView
            {
                Amount = ProviderJson.Text(cost.Value, "amount"),
                Unit = ProviderJson.Text(cost.Value, "unit"),
            },
            PrivacyLevel = ProviderJson.Text(c, "privacy_level"),
            Offline = ProviderJson.Text(c, "offline"),
            Availability = ProviderJson.Text(c, "availability"),
            Limits = ProviderJson.TextItems(c, "limits"),
            Stats = stats is null ? null : new ProviderStatsView
            {
                LatencyMsP50 = ProviderJson.Text(stats.Value, "latency_ms_p50"),
                ThroughputTokensPerSecond = ProviderJson.Text(stats.Value, "throughput_tokens_per_second"),
                MaxOutputTokens = ProviderJson.Text(stats.Value, "max_output_tokens"),
            },
        };
    }

    private static ProviderCandidateView ParseCandidate(JsonElement c)
    {
        var cost = ProviderJson.Object(c, "cost");
        var met = new List<ProviderRequirementView>();
        foreach (var m in ProviderJson.ObjectItems(c, "met")) met.Add(ParseRequirement(m));
        var missing = new List<ProviderRequirementView>();
        foreach (var m in ProviderJson.ObjectItems(c, "missing")) missing.Add(ParseRequirement(m));
        return new ProviderCandidateView
        {
            ProviderId = ProviderJson.Text(c, "provider_id"),
            Name = ProviderJson.Text(c, "name"),
            Kind = ProviderJson.Text(c, "kind"),
            Eligible = ProviderJson.Text(c, "eligible"),
            Chosen = ProviderJson.Text(c, "chosen"),
            Score = ProviderJson.Text(c, "score"),
            Capabilities = ProviderJson.TextItems(c, "capabilities"),
            ContextLimit = ProviderJson.Text(c, "context_limit"),
            Cost = cost is null ? null : new ProviderCostView
            {
                Amount = ProviderJson.Text(cost.Value, "amount"),
                Unit = ProviderJson.Text(cost.Value, "unit"),
            },
            PrivacyLevel = ProviderJson.Text(c, "privacy_level"),
            Offline = ProviderJson.Text(c, "offline"),
            Availability = ProviderJson.Text(c, "availability"),
            ProviderDigest = ProviderJson.Text(c, "provider_digest"),
            Why = ProviderJson.Text(c, "why"),
            Limits = ProviderJson.TextItems(c, "limits"),
            Met = met,
            Missing = missing,
        };
    }

    private static ProviderChosenView ParseChosen(JsonElement c) => new()
    {
        ProviderId = ProviderJson.Text(c, "provider_id"),
        Name = ProviderJson.Text(c, "name"),
        Kind = ProviderJson.Text(c, "kind"),
        Score = ProviderJson.Text(c, "score"),
        ProviderDigest = ProviderJson.Text(c, "provider_digest"),
    };

    private static ProviderRequirementView ParseRequirement(JsonElement m) => new()
    {
        Need = ProviderJson.Text(m, "need"),
        Value = ProviderJson.Text(m, "value"),
        Required = ProviderJson.Text(m, "required"),
        Actual = ProviderJson.Text(m, "actual"),
        Message = ProviderJson.Text(m, "message"),
    };

    private static ProviderInvalidView ParseInvalid(JsonElement i) => new()
    {
        ProviderId = ProviderJson.Text(i, "provider_id"),
        Path = ProviderJson.Text(i, "path"),
        Code = ProviderJson.Text(i, "code"),
        Message = ProviderJson.Text(i, "message"),
        Fix = ProviderJson.Text(i, "fix"),
    };

    private static ProviderIssueView ParseIssue(JsonElement i) => new()
    {
        Severity = ProviderJson.Text(i, "severity"),
        Code = ProviderJson.Text(i, "code"),
        Path = ProviderJson.Text(i, "path"),
        Message = ProviderJson.Text(i, "message"),
        Fix = ProviderJson.Text(i, "fix"),
    };

    private static ProviderPlanRowView ParsePlanRow(JsonElement p) => new()
    {
        Id = ProviderJson.Text(p, "id"),
        PlanDigest = ProviderJson.Text(p, "plan_digest"),
        ChosenProviderId = ProviderJson.Text(p, "chosen_provider_id"),
        ChosenProviderIdPresent = ProviderJson.HasValue(p, "chosen_provider_id"),
        CandidateCount = ProviderJson.Text(p, "candidate_count"),
        EligibleCount = ProviderJson.Text(p, "eligible_count"),
        Routable = ProviderJson.Text(p, "routable"),
        Blocked = ProviderJson.Text(p, "blocked"),
        NeedsDigest = ProviderJson.Text(p, "needs_digest"),
    };
}
