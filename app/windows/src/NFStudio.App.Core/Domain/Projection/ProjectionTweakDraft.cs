namespace NFStudio.App.Core.Domain.Projection;

/// <summary>A-02：旧 ProjectionPage.BuildTweak 的 typed 输入（空白字段不入请求、原值不 Trim；emphasis 由 SelectedIndex 映射）。</summary>
public sealed class ProjectionTweakDraft
{
    public string Prefix { get; init; } = "";
    public string Suffix { get; init; } = "";
    public string Label { get; init; } = "";
    public string Emphasis { get; init; } = "";

    /// <summary>旧 BuildTweak 后 t.Count == 0 的等价判据。</summary>
    public bool IsEmpty =>
        string.IsNullOrWhiteSpace(Prefix) && string.IsNullOrWhiteSpace(Suffix) &&
        string.IsNullOrWhiteSpace(Label) && Emphasis.Length == 0;

    public static ProjectionTweakDraft FromInputs(string? prefix, string? suffix, string? label, int emphasisIndex)
    {
        var emphasis = emphasisIndex == 1 ? "strong" : (emphasisIndex == 2 ? "em" : "");
        return new ProjectionTweakDraft
        {
            Prefix = prefix ?? "",
            Suffix = suffix ?? "",
            Label = label ?? "",
            Emphasis = emphasis,
        };
    }
}

