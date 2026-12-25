namespace NFStudio.App.Core.Domain.Card;

/// <summary>A-02：旧 CardPage.BuildTweak 的 typed 输入（空白字段不入请求、原值不 Trim；emphasis 由 SelectedIndex 映射）。</summary>
public sealed class CardTweakDraft
{
    public string Title { get; init; } = "";
    public string Body { get; init; } = "";
    public string Prefix { get; init; } = "";
    public string Suffix { get; init; } = "";
    public string Emphasis { get; init; } = "";

    /// <summary>旧 BuildTweak 后 t.Count == 0 的等价判据。</summary>
    public bool IsEmpty =>
        string.IsNullOrWhiteSpace(Title) && string.IsNullOrWhiteSpace(Body) &&
        string.IsNullOrWhiteSpace(Prefix) && string.IsNullOrWhiteSpace(Suffix) &&
        Emphasis.Length == 0;

    public static CardTweakDraft FromInputs(string? title, string? body, string? prefix, string? suffix, int emphasisIndex)
    {
        var emphasis = emphasisIndex == 1 ? "strong" : (emphasisIndex == 2 ? "em" : "");
        return new CardTweakDraft
        {
            Title = title ?? "",
            Body = body ?? "",
            Prefix = prefix ?? "",
            Suffix = suffix ?? "",
            Emphasis = emphasis,
        };
    }
}
