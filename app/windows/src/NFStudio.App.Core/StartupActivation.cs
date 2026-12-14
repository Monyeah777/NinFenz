namespace NFStudio.App.Core;

/// <summary>归一化激活请求（OnLaunched / AppInstance.Activated 共用）。</summary>
public sealed record ActivationRequest(string Kind, string[] Args, string CorrelationId, string At);

/// <summary>纯几何：窗口位置/尺寸的默认与夹取（可脱离 UI 单测）。</summary>
public sealed record WindowBounds(int X, int Y, int Width, int Height, bool Maximized = false);

public static class WindowPlacement
{
    public const int MinWidth = 960;
    public const int MinHeight = 640;

    public static WindowBounds Default(int workLeft, int workTop, int workWidth, int workHeight)
    {
        if (workWidth <= 0 || workHeight <= 0) return new WindowBounds(0, 0, 1280, 800);
        var w = Math.Min(1280, Math.Max(Math.Min(MinWidth, workWidth), (int)(workWidth * 0.8)));
        var h = Math.Min(800, Math.Max(Math.Min(MinHeight, workHeight), (int)(workHeight * 0.8)));
        w = Math.Min(w, workWidth);
        h = Math.Min(h, workHeight);
        return new WindowBounds(workLeft + (workWidth - w) / 2, workTop + (workHeight - h) / 2, w, h);
    }

    public static WindowBounds Clamp(WindowBounds desired, int workLeft, int workTop, int workWidth, int workHeight)
    {
        if (workWidth <= 0 || workHeight <= 0) return desired;
        var w = Math.Min(Math.Max(desired.Width, Math.Min(MinWidth, workWidth)), workWidth);
        var h = Math.Min(Math.Max(desired.Height, Math.Min(MinHeight, workHeight)), workHeight);
        var x = Math.Min(Math.Max(desired.X, workLeft), workLeft + workWidth - w);
        var y = Math.Min(Math.Max(desired.Y, workTop), workTop + workHeight - h);
        return desired with { X = x, Y = y, Width = w, Height = h };
    }
}
