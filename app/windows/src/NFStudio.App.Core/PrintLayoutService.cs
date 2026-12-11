namespace NFStudio.App.Core;

public sealed record PrintLayout(double PageWidthMm, double MarginMm, double ScreenWidthDips)
{
    public double ContentWidthMm => PageWidthMm - 2 * MarginMm;
    public double ContentWidthDips => ContentWidthMm / 25.4 * 96.0;
    public double FitScale => Math.Min(1.0, ScreenWidthDips / Math.Max(1, ContentWidthDips));
}
