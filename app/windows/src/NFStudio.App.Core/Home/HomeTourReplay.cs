namespace NFStudio.App.Core;

/// <summary>
/// UX P2-2：壳层「重看 3 步导览」→ 主页的一次性内存请求（不落盘、不改变 HomeOnboardingDone 标记）。
/// Request 由帮助面板触发，ImportPage 构造 / BuildHome 时 Consume；消费一次即清空。
/// </summary>
public static class HomeTourReplay
{
    private static int _pending;

    public static bool Pending => Volatile.Read(ref _pending) == 1;

    public static void Request() => Interlocked.Exchange(ref _pending, 1);

    /// <summary>取走待处理的请求：首次返回 true，之后 false（直到再次 Request）。</summary>
    public static bool Consume() => Interlocked.Exchange(ref _pending, 0) == 1;

    internal static void ResetForTests() => Interlocked.Exchange(ref _pending, 0);
}
