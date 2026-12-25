using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Recording;

/// <summary>A-02：CoreResponse → Recording typed view 的唯一边界（只读 JsonElement，不向页面暴露节点）。</summary>
public static class RecordingViewParser
{
    public static RecordingDraftView? Draft(CoreResponse response)
    {
        var root = RecordingText.Root(response);
        return root is null ? null : DraftFrom(root.Value);
    }

    public static RecordingReplayResultView Replay(CoreResponse response)
    {
        var root = RecordingText.Root(response);
        if (root is null) return new RecordingReplayResultView();
        var r = root.Value;
        return new RecordingReplayResultView { Draft = DraftOf(r), Report = ReportOf(r) };
    }

    public static RecordingCheckView Check(CoreResponse response)
    {
        var root = RecordingText.Root(response);
        if (root is null) return new RecordingCheckView();
        var r = root.Value;
        return new RecordingCheckView
        {
            OkText = RecordingText.Read(r, "ok"),
            Ok = RecordingText.Truth(r, "ok"),
            Verdict = RecordingText.Read(r, "verdict"),
            State = RecordingText.Read(r, "state"),
            ChainOk = RecordingText.Read(r, "chain_ok"),
            DependenciesOk = RecordingText.Read(r, "dependencies_ok"),
            DigestOk = RecordingText.Read(r, "digest_ok"),
            BaseOk = RecordingText.Read(r, "base_ok"),
            RecordingDigest = RecordingText.Read(r, "recording_digest"),
            Issues = RecordingText.ObjectItems(r, "issues").Select(IssueFrom).ToList(),
            Dependencies = RecordingText.ObjectItems(r, "dependencies").Select(DependencyFrom).ToList(),
        };
    }

    public static RecordingSaveResultView Save(CoreResponse response)
    {
        var root = RecordingText.Root(response);
        if (root is null) return new RecordingSaveResultView();
        var r = root.Value;
        var recipe = RecordingText.Object(r, "recipe");
        var spec = RecordingText.Object(r, "spec");
        var graph = RecordingText.Object(r, "graph");
        return new RecordingSaveResultView
        {
            Draft = DraftOf(r),
            RecipeId = RecordingText.Read(recipe, "id"),
            RecipeVersion = RecordingText.Read(recipe, "version"),
            RecipeDigest = RecordingText.Read(recipe, "digest"),
            AlreadySaved = RecordingText.Read(r, "already_saved"),
            SpecId = RecordingText.Read(spec, "id"),
            GraphId = RecordingText.Read(graph, "id"),
        };
    }

    private static RecordingDraftView? DraftOf(JsonElement root)
    {
        var draft = RecordingText.Object(root, "draft");
        return draft is null ? null : DraftFrom(draft.Value);
    }

    private static RecordingReplayView? ReportOf(JsonElement root)
    {
        var report = RecordingText.Object(root, "report");
        return report is null ? null : ReplayFrom(report.Value);
    }

    private static RecordingDraftView DraftFrom(JsonElement root)
    {
        var replay = RecordingText.Object(root, "replay");
        var slots = new List<RecordingStepView?>();
        var steps = RecordingText.Property(root, "steps");
        if (steps is not null && steps.Value.ValueKind == JsonValueKind.Array)
            foreach (var item in steps.Value.EnumerateArray())
                slots.Add(item.ValueKind == JsonValueKind.Object ? StepFrom(item) : null);
        return new RecordingDraftView
        {
            Id = RecordingText.Read(root, "id"),
            State = RecordingText.Read(root, "state"),
            RecordingDigest = RecordingText.Read(root, "recording_digest"),
            HasRecipe = RecordingText.Object(root, "recipe") is not null,
            StepCount = RecordingText.ArrayCount(root, "steps"),
            Steps = RecordingText.ObjectItems(root, "steps").Select(StepFrom).ToList(),
            StepSlots = slots,
            Replay = replay is null ? null : ReplayFrom(replay.Value),
            HasRedactions = RecordingText.ArrayCount(root, "redactions") > 0,
            Redactions = RecordingText.ObjectItems(root, "redactions").Select(RedactionFrom).ToList(),
        };
    }

    private static RecordingStepView StepFrom(JsonElement st)
    {
        var original = RecordingText.Object(st, "original");
        var input = RecordingText.Object(st, "input");
        return new RecordingStepView
        {
            Seq = RecordingText.Read(st, "seq"),
            Action = RecordingText.Read(st, "action"),
            Label = RecordingText.Read(st, "label"),
            Status = RecordingText.Read(st, "status"),
            Exposure = RecordingText.Read(st, "exposure"),
            Preview = RecordingText.Read(st, "preview"),
            Target = RecordingText.Read(st, "target"),
            BeforeDigest = RecordingText.Read(st, "before_digest"),
            AfterDigest = RecordingText.Read(st, "after_digest"),
            HasOriginal = original is not null,
            OriginalDiff = RecordingText.RawValue(original, "diff"),
            InputValue = RecordingText.Read(input, "value"),
        };
    }

    private static RecordingReplayView ReplayFrom(JsonElement r)
    {
        var failure = RecordingText.Object(r, "failure");
        return new RecordingReplayView
        {
            OkText = RecordingText.Read(r, "ok"),
            Ok = RecordingText.Truth(r, "ok"),
            FreshRoot = RecordingText.Read(r, "fresh_root"),
            FinalDigest = RecordingText.Read(r, "final_digest"),
            ExpectedFinalDigest = RecordingText.Read(r, "expected_final_digest"),
            ReplayDigest = RecordingText.Read(r, "replay_digest"),
            Steps = RecordingText.ObjectItems(r, "steps").Select(ReplayStepFrom).ToList(),
            Failure = failure is null ? null : FailureFrom(failure.Value),
        };
    }

    private static RecordingReplayStepView ReplayStepFrom(JsonElement row) => new()
    {
        Seq = RecordingText.Read(row, "seq"),
        Action = RecordingText.Read(row, "action"),
        Status = RecordingText.Read(row, "status"),
        Match = RecordingText.Truth(row, "match"),
        ExpectedAfter = RecordingText.Read(row, "expected_after"),
        ActualAfter = RecordingText.Read(row, "actual_after"),
    };

    private static RecordingFailureView FailureFrom(JsonElement f) => new()
    {
        Seq = RecordingText.Read(f, "seq"),
        Code = RecordingText.Read(f, "code"),
        Expected = RecordingText.Read(f, "expected"),
        Actual = RecordingText.Read(f, "actual"),
        Fix = RecordingText.Read(f, "fix"),
        Message = RecordingText.Read(f, "message"),
    };

    private static RecordingRedactionView RedactionFrom(JsonElement r) => new()
    {
        Seq = RecordingText.Read(r, "seq"),
        Field = RecordingText.Read(r, "field"),
        Exposure = RecordingText.Read(r, "exposure"),
    };

    private static RecordingCheckIssueView IssueFrom(JsonElement it) => new()
    {
        Code = RecordingText.Read(it, "code"),
        Seq = RecordingText.Read(it, "seq"),
        Path = RecordingText.Read(it, "path"),
        Message = RecordingText.Read(it, "message"),
        Fix = RecordingText.Read(it, "fix"),
    };

    private static RecordingCheckDependencyView DependencyFrom(JsonElement dp) => new()
    {
        Seq = RecordingText.Read(dp, "seq"),
        What = RecordingText.Read(dp, "what"),
        NeedsSeq = RecordingText.Read(dp, "needs_seq"),
    };
}