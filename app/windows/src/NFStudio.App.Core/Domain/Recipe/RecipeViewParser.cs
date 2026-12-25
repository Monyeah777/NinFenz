using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Recipe;

/// <summary>A-02：核心响应 -> Recipe typed view 的唯一边界；只读 JsonElement，不构造/改写业务 JSON。
/// 结果不是 JSON object 或不可解析时返回全默认 view（复刻旧空对象回退语义）。</summary>
public static class RecipeViewParser
{
    public static RecipeCardView Card(CoreResponse response)
    {
        var root = RecipeText.Root(response);
        if (root is null) return new RecipeCardView();
        var r = root.Value;
        var example = RecipeText.Object(r, "example");
        var cost = RecipeText.Object(r, "cost_hint");
        var signals = RecipeText.Object(r, "signals");
        return new RecipeCardView
        {
            Status = RecipeText.Read(r, "status"),
            RunnableText = RecipeText.Read(r, "runnable"),
            Title = RecipeText.Read(r, "title"),
            RecipeVersion = RecipeText.Read(RecipeText.Object(r, "recipe_ref"), "version"),
            Form = RecipeText.Read(r, "form"),
            Purpose = RecipeText.Read(r, "purpose"),
            PurposeFrom = RecipeText.Read(r, "purpose_from"),
            CardId = RecipeText.Read(r, "card_id"),
            CardDigest = RecipeText.Read(r, "card_digest"),
            SourceDigest = RecipeText.Read(r, "source_digest"),
            Inputs = ParseInputs(r),
            Outputs = ParseOutputs(r),
            Constraints = ParseConstraints(r),
            Gates = ParseGates(r),
            Example = new RecipeCardExampleView
            {
                Name = RecipeText.Read(example, "name"),
                LastResult = RecipeText.Read(example, "last_result"),
                ExpectedOutputDigest = RecipeText.Read(example, "expected_output_digest"),
                RunRef = RecipeText.Read(example, "run_ref"),
            },
            Cost = new RecipeCardCostView
            {
                Basis = RecipeText.Read(cost, "basis"),
                Note = RecipeText.Read(cost, "note"),
            },
            Signals = ParseSignals(signals),
            Gaps = ParseGaps(r),
        };
    }

    private static List<RecipeCardInputView> ParseInputs(JsonElement r)
    {
        var list = new List<RecipeCardInputView>();
        foreach (var el in RecipeText.ObjectItems(r, "inputs"))
            list.Add(new RecipeCardInputView
            {
                Slot = RecipeText.Read(el, "slot"),
                Name = RecipeText.Read(el, "name"),
                RequiredRaw = RecipeText.RawValue(el, "required"),
                Kind = RecipeText.Read(el, "kind"),
                From = RecipeText.Read(el, "from"),
                HasExample = RecipeText.HasText(el, "example"),
            });
        return list;
    }

    private static List<RecipeCardOutputView> ParseOutputs(JsonElement r)
    {
        var list = new List<RecipeCardOutputView>();
        foreach (var el in RecipeText.ObjectItems(r, "outputs"))
            list.Add(new RecipeCardOutputView
            {
                Label = RecipeText.Read(el, "label"),
                Form = RecipeText.Read(el, "form"),
                From = RecipeText.Read(el, "from"),
            });
        return list;
    }

    private static List<RecipeCardConstraintView> ParseConstraints(JsonElement r)
    {
        var list = new List<RecipeCardConstraintView>();
        foreach (var el in RecipeText.ObjectItems(r, "constraints"))
            list.Add(new RecipeCardConstraintView
            {
                Text = RecipeText.Read(el, "text"),
                Source = RecipeText.Read(el, "source"),
            });
        return list;
    }

    private static List<RecipeCardGateView> ParseGates(JsonElement r)
    {
        var list = new List<RecipeCardGateView>();
        foreach (var el in RecipeText.ObjectItems(r, "gates"))
            list.Add(new RecipeCardGateView
            {
                Step = RecipeText.Read(el, "step"),
                BlockOn = RecipeText.Read(el, "block_on"),
                Prompt = RecipeText.Read(el, "prompt"),
            });
        return list;
    }

    private static List<RecipeCardGapView> ParseGaps(JsonElement r)
    {
        var list = new List<RecipeCardGapView>();
        foreach (var el in RecipeText.ObjectItems(r, "gaps"))
            list.Add(new RecipeCardGapView
            {
                Code = RecipeText.Read(el, "code"),
                Message = RecipeText.Read(el, "message"),
                Fix = RecipeText.Read(el, "fix"),
            });
        return list;
    }

    private static RecipeCardSignalsView ParseSignals(JsonElement? sg)
    {
        if (sg is null) return new RecipeCardSignalsView();
        var latency = RecipeText.Object(sg.Value, "latency");
        var errors = RecipeText.Object(sg.Value, "errors");
        var saturation = RecipeText.Object(sg.Value, "saturation");
        return new RecipeCardSignalsView
        {
            Window = RecipeText.Read(sg, "window"),
            RunsRaw = RecipeText.RawValue(sg, "runs"),
            P50MsRaw = RecipeText.RawValue(latency, "p50_ms"),
            P95MsRaw = RecipeText.RawValue(latency, "p95_ms"),
            RatePpmRaw = RecipeText.RawValue(errors, "rate_ppm"),
            SaturationBasisRaw = RecipeText.RawValue(saturation, "basis"),
            AsOf = RecipeText.Read(sg, "as_of"),
        };
    }

    public static RecipeDraftView StartDraft(CoreResponse response)
    {
        var r = RecipeText.Root(response);
        return new RecipeDraftView { Path = RecipeText.Read(r, "path") };
    }

    private static RecipeVersionRefView VersionRef(JsonElement? el) =>
        new()
        {
            Id = RecipeText.Read(el, "recipe_id"),
            Version = RecipeText.Read(el, "version"),
            Digest = RecipeText.Read(el, "digest"),
        };

    private static RecipeOrderRefView OrderRef(JsonElement? el) =>
        new()
        {
            OrderId = RecipeText.Read(el, "order_id"),
            RevisionRaw = RecipeText.RawValue(el, "revision"),
        };

    private static RecipeDecisionView Decision(JsonElement? el) =>
        new()
        {
            Kind = RecipeText.Read(el, "kind"),
            Reason = RecipeText.Read(el, "reason"),
            By = RecipeText.Read(el, "by"),
            At = RecipeText.Read(el, "at"),
        };

    private static RecipeAppliedView Applied(JsonElement? el)
    {
        if (el is null) return new RecipeAppliedView();
        var nr = RecipeText.Object(el.Value, "new_order_ref");
        var ver = RecipeText.Object(el.Value, "verification");
        return new RecipeAppliedView
        {
            NewOrderRef = OrderRef(nr),
            ReleaseDigest = RecipeText.Read(nr, "release_digest"),
            Verification = new RecipeVerificationView
            {
                ParamOkRaw = RecipeText.RawValue(ver, "param_ok"),
                CanBuild = RecipeText.Read(ver, "can_build"),
                DryRunVerdictRaw = RecipeText.RawValue(ver, "dry_run_verdict"),
            },
        };
    }

    private static List<RecipeIssueView> Issues(JsonElement parent, string name)
    {
        var list = new List<RecipeIssueView>();
        foreach (var el in RecipeText.ObjectItems(parent, name))
            list.Add(new RecipeIssueView
            {
                Code = RecipeText.Read(el, "code"),
                Path = RecipeText.Read(el, "path"),
                Message = RecipeText.Read(el, "message"),
                Fix = RecipeText.Read(el, "fix"),
            });
        return list;
    }

    private static RecipePreviewView PreviewView(JsonElement? pv)
    {
        if (pv is null) return new RecipePreviewView();
        var p = pv.Value;
        return new RecipePreviewView
        {
            Impact = RecipeText.Read(p, "impact"),
            CanBuild = RecipeText.Read(p, "can_build"),
            DryRunVerdictRaw = RecipeText.RawValue(p, "dry_run_verdict"),
            ParametersSource = RecipeText.Read(p, "parameters_source"),
            ParametersRaw = RecipeText.RawValue(p, "parameters"),
            EffectiveParametersRaw = RecipeText.RawValue(p, "effective_parameters"),
            DefaultedRaw = RecipeText.RawValue(p, "defaulted"),
            ParamIssues = Issues(p, "param_issues"),
            Blockers = Issues(p, "blockers"),
        };
    }

    public static RecipeUpgradeListView Upgrades(CoreResponse response)
    {
        var root = RecipeText.Root(response);
        if (root is null) return new RecipeUpgradeListView();
        var r = root.Value;
        var items = new List<RecipeUpgradeItemView>();
        foreach (var el in RecipeText.ObjectItems(r, "items"))
        {
            var affected = new List<RecipeAffectedOrderView>();
            foreach (var a in RecipeText.ObjectItems(el, "affected"))
                affected.Add(new RecipeAffectedOrderView
                {
                    OrderId = RecipeText.Read(a, "order_id"),
                    RevisionRaw = RecipeText.RawValue(a, "revision"),
                    State = RecipeText.Read(a, "state"),
                    IsCurrentRaw = RecipeText.RawValue(a, "is_current"),
                });
            items.Add(new RecipeUpgradeItemView
            {
                RecipeId = RecipeText.Read(el, "recipe_id"),
                From = VersionRef(RecipeText.Object(el, "from")),
                To = VersionRef(RecipeText.Object(el, "to")),
                SameVersionDiffDigest = RecipeText.Truth(el, "same_version_diff_digest"),
                SemverRelation = RecipeText.Read(el, "semver_relation"),
                BreakingRaw = RecipeText.RawValue(el, "breaking"),
                AffectedCountRaw = RecipeText.RawValue(el, "affected_count"),
                Affected = affected,
            });
        }
        return new RecipeUpgradeListView { Items = items, ItemsCount = RecipeText.ArrayCount(r, "items") };
    }

    public static RecipeDiffView Diff(CoreResponse response)
    {
        var root = RecipeText.Root(response);
        if (root is null) return new RecipeDiffView();
        var r = root.Value;
        var sev = RecipeText.Object(r, "severity");
        var changes = new List<RecipeDiffChangeView>();
        foreach (var el in RecipeText.ObjectItems(r, "changes"))
            changes.Add(new RecipeDiffChangeView
            {
                Kind = RecipeText.Read(el, "kind"),
                Breaking = RecipeText.Truth(el, "breaking"),
                Path = RecipeText.Read(el, "path"),
                Reason = RecipeText.Read(el, "reason"),
                OldRaw = RecipeText.RawValue(el, "old"),
                NewRaw = RecipeText.RawValue(el, "new"),
            });
        return new RecipeDiffView
        {
            From = VersionRef(RecipeText.Object(r, "from")),
            To = VersionRef(RecipeText.Object(r, "to")),
            SameRaw = RecipeText.RawValue(r, "same"),
            SameVersionDiffDigestRaw = RecipeText.RawValue(r, "same_version_diff_digest"),
            Severity = new RecipeSeverityView
            {
                BreakingRaw = RecipeText.RawValue(sev, "breaking"),
                CompatibleRaw = RecipeText.RawValue(sev, "compatible"),
                ReasonsRaw = RecipeText.RawValue(sev, "reasons"),
            },
            FromDigest = RecipeText.Read(RecipeText.Object(r, "from"), "digest"),
            ToDigest = RecipeText.Read(RecipeText.Object(r, "to"), "digest"),
            DiffDigest = RecipeText.Read(r, "diff_digest"),
            Changes = changes,
            ChangesCount = RecipeText.ArrayCount(r, "changes"),
        };
    }

    public static RecipePreviewResultView Preview(CoreResponse response)
    {
        var root = RecipeText.Root(response);
        if (root is null) return new RecipePreviewResultView();
        var r = root.Value;
        return new RecipePreviewResultView
        {
            Preview = PreviewView(RecipeText.Object(r, "preview")),
            OrderRef = OrderRef(RecipeText.Object(r, "order_ref")),
            FromVersion = RecipeText.Read(RecipeText.Object(r, "from"), "version"),
            ToVersion = RecipeText.Read(RecipeText.Object(r, "to"), "version"),
            MigrationDigest = RecipeText.Read(r, "migration_digest"),
            DiffDigest = RecipeText.Read(r, "diff_digest"),
            Id = RecipeText.Read(r, "id"),
        };
    }

    public static RecipeApplyResultView Apply(CoreResponse response)
    {
        var root = RecipeText.Root(response);
        if (root is null) return new RecipeApplyResultView();
        var r = root.Value;
        return new RecipeApplyResultView
        {
            State = RecipeText.Read(r, "state"),
            Id = RecipeText.Read(r, "id"),
            Applied = Applied(RecipeText.Object(r, "applied")),
            MigrationDigest = RecipeText.Read(r, "migration_digest"),
        };
    }

    public static RecipeStayResultView Stay(CoreResponse response)
    {
        var root = RecipeText.Root(response);
        if (root is null) return new RecipeStayResultView();
        var r = root.Value;
        return new RecipeStayResultView
        {
            State = RecipeText.Read(r, "state"),
            Decision = Decision(RecipeText.Object(r, "decision")),
            Id = RecipeText.Read(r, "id"),
            MigrationDigest = RecipeText.Read(r, "migration_digest"),
        };
    }

    private static RecipeMigrationView Migration(JsonElement el) =>
        new()
        {
            Id = RecipeText.Read(el, "id"),
            State = RecipeText.Read(el, "state"),
            Decision = Decision(RecipeText.Object(el, "decision")),
            OrderRef = OrderRef(RecipeText.Object(el, "order_ref")),
            Applied = Applied(RecipeText.Object(el, "applied")),
            RollbackOf = RecipeText.Read(el, "rollback_of"),
            RolledBackBy = RecipeText.Read(el, "rolled_back_by"),
            FromVersion = RecipeText.Read(RecipeText.Object(el, "from"), "version"),
            ToVersion = RecipeText.Read(RecipeText.Object(el, "to"), "version"),
            DiffDigest = RecipeText.Read(el, "diff_digest"),
            MigrationDigest = RecipeText.Read(el, "migration_digest"),
        };

    public static RecipeMigrationListView List(CoreResponse response)
    {
        var root = RecipeText.Root(response);
        if (root is null) return new RecipeMigrationListView();
        var r = root.Value;
        var items = new List<RecipeMigrationView>();
        foreach (var el in RecipeText.ObjectItems(r, "items")) items.Add(Migration(el));
        var invalid = new List<RecipeInvalidMigrationView>();
        foreach (var el in RecipeText.ObjectItems(r, "invalid"))
        {
            var err = RecipeText.Object(el, "error");
            invalid.Add(new RecipeInvalidMigrationView
            {
                File = RecipeText.Read(el, "file"),
                Code = RecipeText.Read(err, "code"),
                Message = RecipeText.Read(err, "message"),
            });
        }
        return new RecipeMigrationListView
        {
            Items = items,
            Invalid = invalid,
            ItemsCount = RecipeText.ArrayCount(r, "items"),
            InvalidCount = RecipeText.ArrayCount(r, "invalid"),
            TotalRaw = RecipeText.RawValue(r, "total"),
        };
    }

    public static RecipeVerifyView Verify(CoreResponse response)
    {
        var root = RecipeText.Root(response);
        if (root is null) return new RecipeVerifyView();
        var r = root.Value;
        return new RecipeVerifyView
        {
            OkRaw = RecipeText.RawValue(r, "ok"),
            Verdict = RecipeText.Read(r, "verdict"),
            State = RecipeText.Read(r, "state"),
            DigestMatchRaw = RecipeText.RawValue(r, "digest_match"),
            ChecksRaw = RecipeText.RawValue(r, "checks"),
            Issues = Issues(r, "issues"),
        };
    }

    public static RecipeRollbackPreviewResultView RollbackPreview(CoreResponse response)
    {
        var root = RecipeText.Root(response);
        if (root is null) return new RecipeRollbackPreviewResultView();
        var r = root.Value;
        return new RecipeRollbackPreviewResultView
        {
            RollbackOf = RecipeText.Read(r, "rollback_of"),
            Preview = PreviewView(RecipeText.Object(r, "preview")),
            FromVersion = RecipeText.Read(RecipeText.Object(r, "from"), "version"),
            ToVersion = RecipeText.Read(RecipeText.Object(r, "to"), "version"),
            MigrationDigest = RecipeText.Read(r, "migration_digest"),
            DiffDigest = RecipeText.Read(r, "diff_digest"),
        };
    }

    public static RecipeRollbackResultView Rollback(CoreResponse response)
    {
        var root = RecipeText.Root(response);
        if (root is null) return new RecipeRollbackResultView();
        var r = root.Value;
        return new RecipeRollbackResultView
        {
            Id = RecipeText.Read(r, "id"),
            RollbackOf = RecipeText.Read(r, "rollback_of"),
            Applied = Applied(RecipeText.Object(r, "applied")),
            MigrationDigest = RecipeText.Read(r, "migration_digest"),
        };
    }
}
