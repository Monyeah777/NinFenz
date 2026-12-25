namespace NFStudio.App.Core.Domain.Recording;

/// <summary>A-02：RecordingPage 的 typed 读面（字段保持旧 S()/Raw() 的文本语义）。</summary>
public sealed class RecordingStepView
{
    public string Seq { get; init; } = "";
    public string Action { get; init; } = "";
    public string Label { get; init; } = "";
    public string Status { get; init; } = "";
    public string Exposure { get; init; } = "";
    public string Preview { get; init; } = "";
    public string Target { get; init; } = "";
    public string BeforeDigest { get; init; } = "";
    public string AfterDigest { get; init; } = "";
    public bool HasOriginal { get; init; }
    public string OriginalDiff { get; init; } = "";
    public string InputValue { get; init; } = "";
    public string ReviewValue => Exposure == "public" ? InputValue : "";
}

public sealed class RecordingFailureView
{
    public string Seq { get; init; } = "";
    public string Code { get; init; } = "";
    public string Expected { get; init; } = "";
    public string Actual { get; init; } = "";
    public string Fix { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed class RecordingReplayStepView
{
    public string Seq { get; init; } = "";
    public string Action { get; init; } = "";
    public string Status { get; init; } = "";
    public bool Match { get; init; }
    public string ExpectedAfter { get; init; } = "";
    public string ActualAfter { get; init; } = "";
}

public sealed class RecordingReplayView
{
    public string OkText { get; init; } = "";
    public bool Ok { get; init; }
    public string FreshRoot { get; init; } = "";
    public string FinalDigest { get; init; } = "";
    public string ExpectedFinalDigest { get; init; } = "";
    public string ReplayDigest { get; init; } = "";
    public IReadOnlyList<RecordingReplayStepView> Steps { get; init; } = Array.Empty<RecordingReplayStepView>();
    public RecordingFailureView? Failure { get; init; }
}

public sealed class RecordingRedactionView
{
    public string Seq { get; init; } = "";
    public string Field { get; init; } = "";
    public string Exposure { get; init; } = "";
}

public sealed class RecordingDraftView
{
    public string Id { get; init; } = "";
    public string State { get; init; } = "";
    public string RecordingDigest { get; init; } = "";
    public bool HasRecipe { get; init; }
    public int StepCount { get; init; }
    public IReadOnlyList<RecordingStepView> Steps { get; init; } = Array.Empty<RecordingStepView>();
    /// <summary>按原始 steps 数组下标保留空位（旧 SelectedStep 以原始下标读步骤数组）；畸形项为 null。</summary>
    public IReadOnlyList<RecordingStepView?> StepSlots { get; init; } = Array.Empty<RecordingStepView?>();
    public RecordingReplayView? Replay { get; init; }
    public bool HasRedactions { get; init; }
    public IReadOnlyList<RecordingRedactionView> Redactions { get; init; } = Array.Empty<RecordingRedactionView>();
}

public sealed class RecordingCheckIssueView
{
    public string Code { get; init; } = "";
    public string Seq { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class RecordingCheckDependencyView
{
    public string Seq { get; init; } = "";
    public string What { get; init; } = "";
    public string NeedsSeq { get; init; } = "";
}

public sealed class RecordingCheckView
{
    public string OkText { get; init; } = "";
    public bool Ok { get; init; }
    public string Verdict { get; init; } = "";
    public string State { get; init; } = "";
    public string ChainOk { get; init; } = "";
    public string DependenciesOk { get; init; } = "";
    public string DigestOk { get; init; } = "";
    public string BaseOk { get; init; } = "";
    public string RecordingDigest { get; init; } = "";
    public IReadOnlyList<RecordingCheckIssueView> Issues { get; init; } = Array.Empty<RecordingCheckIssueView>();
    public IReadOnlyList<RecordingCheckDependencyView> Dependencies { get; init; } = Array.Empty<RecordingCheckDependencyView>();
}

public sealed class RecordingReplayResultView
{
    public RecordingDraftView? Draft { get; init; }
    public RecordingReplayView? Report { get; init; }
}

public sealed class RecordingSaveResultView
{
    public RecordingDraftView? Draft { get; init; }
    public string RecipeId { get; init; } = "";
    public string RecipeVersion { get; init; } = "";
    public string RecipeDigest { get; init; } = "";
    public string AlreadySaved { get; init; } = "";
    public string SpecId { get; init; } = "";
    public string GraphId { get; init; } = "";
}