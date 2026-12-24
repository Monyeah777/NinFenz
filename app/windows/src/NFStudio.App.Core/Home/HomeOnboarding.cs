namespace NFStudio.App.Core;

/// <summary>UX P1-1 首次导览的一步：一次只讲一个概念（单 → 五段 → 证据）。</summary>
public sealed record HomeTourStep(
    int Number,
    int Total,
    string Eyebrow,
    string Title,
    string Body,
    string Note,
    string PrimaryAction,
    bool IsLast);

/// <summary>
/// UX P1-1 首次运行 3 步导览的纯状态机（不依赖 XAML；完成/跳过后由 AppSettings 持久化只出现一次）。
/// </summary>
public sealed class HomeOnboardingProgress
{
    public const int StepCount = 3;

    public int Index { get; private set; }
    public bool IsFinished { get; private set; }
    public bool HasPrevious => Index > 0;
    public bool IsLastStep => Index >= StepCount - 1;

    public HomeTourStep Current => new(
        Index + 1,
        StepCount,
        HomeCopy.TourEyebrow(Index, StepCount),
        HomeCopy.TourTitle(Index),
        HomeCopy.TourBody(Index),
        HomeCopy.TourNote(Index),
        IsLastStep ? HomeCopy.TourFinish() : HomeCopy.TourNext(),
        IsLastStep);

    /// <summary>前进到下一步；已在最后一步时结束导览并返回 false。</summary>
    public bool Next()
    {
        if (IsFinished) return false;
        if (IsLastStep) { IsFinished = true; return false; }
        Index++;
        return true;
    }

    /// <summary>后退一步；导览已结束时回到最后一步。</summary>
    public bool Back()
    {
        if (IsFinished) { IsFinished = false; return true; }
        if (Index <= 0) return false;
        Index--;
        return true;
    }

    public void Skip() => IsFinished = true;

    public void Complete() => IsFinished = true;

    public void Restart()
    {
        Index = 0;
        IsFinished = false;
    }
}
