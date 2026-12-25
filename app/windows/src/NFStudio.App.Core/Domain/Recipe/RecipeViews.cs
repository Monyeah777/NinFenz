using System;
using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.Recipe;

/// <summary>A-02：RecipePage 做法卡读面的 typed view（字段保持旧 Str/Raw 的文本语义）。</summary>
public sealed class RecipeCardInputView
{
    public string Slot { get; init; } = "";
    public string Name { get; init; } = "";
    public string RequiredRaw { get; init; } = "";
    public string Kind { get; init; } = "";
    public string From { get; init; } = "";
    public bool HasExample { get; init; }
}

public sealed class RecipeCardOutputView
{
    public string Label { get; init; } = "";
    public string Form { get; init; } = "";
    public string From { get; init; } = "";
}

public sealed class RecipeCardConstraintView
{
    public string Text { get; init; } = "";
    public string Source { get; init; } = "";
}

public sealed class RecipeCardGateView
{
    public string Step { get; init; } = "";
    public string BlockOn { get; init; } = "";
    public string Prompt { get; init; } = "";
}

public sealed class RecipeCardExampleView
{
    public string Name { get; init; } = "";
    public string LastResult { get; init; } = "";
    public string ExpectedOutputDigest { get; init; } = "";
    public string RunRef { get; init; } = "";
}

public sealed class RecipeCardCostView
{
    public string Basis { get; init; } = "";
    public string Note { get; init; } = "";
}

public sealed class RecipeCardSignalsView
{
    public string Window { get; init; } = "";
    public string RunsRaw { get; init; } = "";
    public string P50MsRaw { get; init; } = "";
    public string P95MsRaw { get; init; } = "";
    public string RatePpmRaw { get; init; } = "";
    public string SaturationBasisRaw { get; init; } = "";
    public string AsOf { get; init; } = "";
}

public sealed class RecipeCardGapView
{
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class RecipeCardView
{
    public string Status { get; init; } = "";
    public string RunnableText { get; init; } = "";
    public string Title { get; init; } = "";
    public string RecipeVersion { get; init; } = "";
    public string Form { get; init; } = "";
    public string Purpose { get; init; } = "";
    public string PurposeFrom { get; init; } = "";
    public string CardId { get; init; } = "";
    public string CardDigest { get; init; } = "";
    public string SourceDigest { get; init; } = "";
    public IReadOnlyList<RecipeCardInputView> Inputs { get; init; } = Array.Empty<RecipeCardInputView>();
    public IReadOnlyList<RecipeCardOutputView> Outputs { get; init; } = Array.Empty<RecipeCardOutputView>();
    public IReadOnlyList<RecipeCardConstraintView> Constraints { get; init; } = Array.Empty<RecipeCardConstraintView>();
    public IReadOnlyList<RecipeCardGateView> Gates { get; init; } = Array.Empty<RecipeCardGateView>();
    public RecipeCardExampleView Example { get; init; } = new();
    public RecipeCardCostView Cost { get; init; } = new();
    public RecipeCardSignalsView Signals { get; init; } = new();
    public IReadOnlyList<RecipeCardGapView> Gaps { get; init; } = Array.Empty<RecipeCardGapView>();
}

public sealed class RecipeDraftView
{
    public string Path { get; init; } = "";
}

public sealed class RecipeVersionRefView
{
    public string Id { get; init; } = "";
    public string Version { get; init; } = "";
    public string Digest { get; init; } = "";
}

public sealed class RecipeAffectedOrderView
{
    public string OrderId { get; init; } = "";
    public string RevisionRaw { get; init; } = "";
    public string State { get; init; } = "";
    public string IsCurrentRaw { get; init; } = "";
}

public sealed class RecipeUpgradeItemView
{
    public string RecipeId { get; init; } = "";
    public RecipeVersionRefView From { get; init; } = new();
    public RecipeVersionRefView To { get; init; } = new();
    public bool SameVersionDiffDigest { get; init; }
    public string SemverRelation { get; init; } = "";
    public string BreakingRaw { get; init; } = "";
    public string AffectedCountRaw { get; init; } = "";
    public IReadOnlyList<RecipeAffectedOrderView> Affected { get; init; } = Array.Empty<RecipeAffectedOrderView>();
}

public sealed class RecipeUpgradeListView
{
    public IReadOnlyList<RecipeUpgradeItemView> Items { get; init; } = Array.Empty<RecipeUpgradeItemView>();
    public int ItemsCount { get; init; }
}

public sealed class RecipeSeverityView
{
    public string BreakingRaw { get; init; } = "";
    public string CompatibleRaw { get; init; } = "";
    public string ReasonsRaw { get; init; } = "";
}

public sealed class RecipeDiffChangeView
{
    public string Kind { get; init; } = "";
    public bool Breaking { get; init; }
    public string Path { get; init; } = "";
    public string Reason { get; init; } = "";
    public string OldRaw { get; init; } = "";
    public string NewRaw { get; init; } = "";
}

public sealed class RecipeDiffView
{
    public RecipeVersionRefView From { get; init; } = new();
    public RecipeVersionRefView To { get; init; } = new();
    public string SameRaw { get; init; } = "";
    public string SameVersionDiffDigestRaw { get; init; } = "";
    public RecipeSeverityView Severity { get; init; } = new();
    public string FromDigest { get; init; } = "";
    public string ToDigest { get; init; } = "";
    public string DiffDigest { get; init; } = "";
    public IReadOnlyList<RecipeDiffChangeView> Changes { get; init; } = Array.Empty<RecipeDiffChangeView>();
    public int ChangesCount { get; init; }
}

public sealed class RecipeIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class RecipePreviewView
{
    public string Impact { get; init; } = "";
    public string CanBuild { get; init; } = "";
    public string DryRunVerdictRaw { get; init; } = "";
    public string ParametersSource { get; init; } = "";
    public string ParametersRaw { get; init; } = "";
    public string EffectiveParametersRaw { get; init; } = "";
    public string DefaultedRaw { get; init; } = "";
    public IReadOnlyList<RecipeIssueView> ParamIssues { get; init; } = Array.Empty<RecipeIssueView>();
    public IReadOnlyList<RecipeIssueView> Blockers { get; init; } = Array.Empty<RecipeIssueView>();
}

public sealed class RecipeOrderRefView
{
    public string OrderId { get; init; } = "";
    public string RevisionRaw { get; init; } = "";
}

public sealed class RecipePreviewResultView
{
    public RecipePreviewView Preview { get; init; } = new();
    public RecipeOrderRefView OrderRef { get; init; } = new();
    public string FromVersion { get; init; } = "";
    public string ToVersion { get; init; } = "";
    public string MigrationDigest { get; init; } = "";
    public string DiffDigest { get; init; } = "";
    public string Id { get; init; } = "";
}

public sealed class RecipeVerificationView
{
    public string ParamOkRaw { get; init; } = "";
    public string CanBuild { get; init; } = "";
    public string DryRunVerdictRaw { get; init; } = "";
}

public sealed class RecipeAppliedView
{
    public RecipeOrderRefView NewOrderRef { get; init; } = new();
    public string ReleaseDigest { get; init; } = "";
    public RecipeVerificationView Verification { get; init; } = new();
}

public sealed class RecipeApplyResultView
{
    public string State { get; init; } = "";
    public string Id { get; init; } = "";
    public RecipeAppliedView Applied { get; init; } = new();
    public string MigrationDigest { get; init; } = "";
}

public sealed class RecipeDecisionView
{
    public string Kind { get; init; } = "";
    public string Reason { get; init; } = "";
    public string By { get; init; } = "";
    public string At { get; init; } = "";
}

public sealed class RecipeStayResultView
{
    public string State { get; init; } = "";
    public RecipeDecisionView Decision { get; init; } = new();
    public string Id { get; init; } = "";
    public string MigrationDigest { get; init; } = "";
}

public sealed class RecipeMigrationView
{
    public string Id { get; init; } = "";
    public string State { get; init; } = "";
    public RecipeDecisionView Decision { get; init; } = new();
    public RecipeOrderRefView OrderRef { get; init; } = new();
    public RecipeAppliedView Applied { get; init; } = new();
    public string RollbackOf { get; init; } = "";
    public string RolledBackBy { get; init; } = "";
    public string FromVersion { get; init; } = "";
    public string ToVersion { get; init; } = "";
    public string DiffDigest { get; init; } = "";
    public string MigrationDigest { get; init; } = "";
}

public sealed class RecipeInvalidMigrationView
{
    public string File { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed class RecipeMigrationListView
{
    public IReadOnlyList<RecipeMigrationView> Items { get; init; } = Array.Empty<RecipeMigrationView>();
    public IReadOnlyList<RecipeInvalidMigrationView> Invalid { get; init; } = Array.Empty<RecipeInvalidMigrationView>();
    public int ItemsCount { get; init; }
    public int InvalidCount { get; init; }
    public string TotalRaw { get; init; } = "";
}

public sealed class RecipeVerifyView
{
    public string OkRaw { get; init; } = "";
    public string Verdict { get; init; } = "";
    public string State { get; init; } = "";
    public string DigestMatchRaw { get; init; } = "";
    public string ChecksRaw { get; init; } = "";
    public IReadOnlyList<RecipeIssueView> Issues { get; init; } = Array.Empty<RecipeIssueView>();
}

public sealed class RecipeRollbackPreviewResultView
{
    public string RollbackOf { get; init; } = "";
    public RecipePreviewView Preview { get; init; } = new();
    public string FromVersion { get; init; } = "";
    public string ToVersion { get; init; } = "";
    public string MigrationDigest { get; init; } = "";
    public string DiffDigest { get; init; } = "";
}

public sealed class RecipeRollbackResultView
{
    public string Id { get; init; } = "";
    public string RollbackOf { get; init; } = "";
    public RecipeAppliedView Applied { get; init; } = new();
    public string MigrationDigest { get; init; } = "";
}
