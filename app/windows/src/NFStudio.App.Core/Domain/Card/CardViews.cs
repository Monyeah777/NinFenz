namespace NFStudio.App.Core.Domain.Card;

/// <summary>A-02：CardPage 的 typed 读面（旧页面 S(...) 文本语义：缺失/null 为空，非字符串取紧凑 JSON 文本）。</summary>
public sealed class CardListView
{
    public string Count { get; init; } = "";
    public List<CardListDeckView> Decks { get; init; } = new();
}

public sealed class CardListDeckView
{
    public string Id { get; init; } = "";
    public string Title { get; init; } = "";
    public string State { get; init; } = "";
    public string Ready { get; init; } = "";
    public string CardCount { get; init; } = "";
    public CardPendingCountsView Pending { get; init; } = new();
    public string DeckDigest { get; init; } = "";
}

public sealed class CardPendingCountsView
{
    public string Changed { get; init; } = "";
    public string Added { get; init; } = "";
    public string Removed { get; init; } = "";
    public string Unchanged { get; init; } = "";
}

public sealed class CardRuleView
{
    public string Id { get; init; } = "";
    public string Builtin { get; init; } = "";
    public CardRuleDetailView Rule { get; init; } = new();
    public string RuleDigest { get; init; } = "";
    public string Valid { get; init; } = "";
}

public sealed class CardRuleDetailView
{
    public string Order { get; init; } = "";
    public string Cover { get; init; } = "";
    public string Body { get; init; } = "";
    public string SourceFootnote { get; init; } = "";
}

/// <summary>card-show 的结果视图（旧页面 res.Result 为 object 才走此路径，否则页面 Err）。</summary>
public sealed class CardDeckView
{
    public string DeckDigest { get; init; } = "";
    public string State { get; init; } = "";
    public string Ready { get; init; } = "";
    public string RuleId { get; init; } = "";
    public string RuleVersion { get; init; } = "";
    public string RuleDigest { get; init; } = "";
    public string RuleChanged { get; init; } = "";
    public string SourceVersionDigest { get; init; } = "";
    public string SourceGraphId { get; init; } = "";
    public bool Historical { get; init; }
    public List<CardItemView> Cards { get; init; } = new();
    public List<CardIssueView> Issues { get; init; } = new();
    public CardPendingCountsView PendingSummary { get; init; } = new();
    public CardDiffView? Pending { get; init; }
}

public sealed class CardItemView
{
    public string Id { get; init; } = "";
    public string Role { get; init; } = "";
    public string Ordinal { get; init; } = "";
    public string State { get; init; } = "";
    public string Title { get; init; } = "";
    public string Body { get; init; } = "";
    public CardRationaleView Rationale { get; init; } = new();
    public CardTweakView? Tweak { get; init; }
    public string TweakDigest { get; init; } = "";
    public List<CardSourceRefView> SourceRefs { get; init; } = new();
    public string SourceDigest { get; init; } = "";
    public string BaseDigest { get; init; } = "";
    public string RenderDigest { get; init; } = "";
}

public sealed class CardRationaleView
{
    public string Rule { get; init; } = "";
    public string RuleId { get; init; } = "";
    public string Basis { get; init; } = "";
    public string Why { get; init; } = "";
    public string Path { get; init; } = "";
}

/// <summary>A-02：tweak 对象视图；RawJson 复刻旧 t.ToJsonString()（null 由页面显示为 "null"）。</summary>
public sealed class CardTweakView
{
    public string Title { get; init; } = "";
    public string Body { get; init; } = "";
    public string Prefix { get; init; } = "";
    public string Suffix { get; init; } = "";
    public string Emphasis { get; init; } = "";
    public string RawJson { get; init; } = "{}";
}

public sealed class CardSourceRefView
{
    public string SourceId { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public string Version { get; init; } = "";
    public string Digest { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed class CardIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class CardDiffView
{
    public CardDiffSummaryView Summary { get; init; } = new();
    public List<CardDiffCardView> Added { get; init; } = new();
    public List<CardDiffCardView> Removed { get; init; } = new();
    public List<CardDiffChangedView> Changed { get; init; } = new();
    public string DiffDigest { get; init; } = "";
}

public sealed class CardDiffSummaryView
{
    public string Changed { get; init; } = "";
    public string Added { get; init; } = "";
    public string Removed { get; init; } = "";
    public string Unchanged { get; init; } = "";
}

public sealed class CardDiffCardView
{
    public string CardId { get; init; } = "";
    public string Role { get; init; } = "";
    public string Ordinal { get; init; } = "";
}

public sealed class CardDiffSideView
{
    public string Title { get; init; } = "";
    public string Body { get; init; } = "";
}

public sealed class CardDiffChangedView
{
    public string CardId { get; init; } = "";
    public string Role { get; init; } = "";
    public CardDiffSideView Before { get; init; } = new();
    public CardDiffSideView After { get; init; } = new();
    /// <summary>旧页面只看 source_refs[0] 且必须是 object 才拼接 source/path。</summary>
    public CardSourceRefView? FirstSourceRef { get; init; }
    public string BeforeDigest { get; init; } = "";
    public string AfterDigest { get; init; } = "";
}

/// <summary>card-reproject/tweak/reset 的响应视图：changed/added/removed 计数按旧数组 Count（原始数组长度）。</summary>
public sealed class CardWriteView
{
    public string PreviousDeckDigest { get; init; } = "";
    public int ChangedCount { get; init; }
    public int AddedCount { get; init; }
    public int RemovedCount { get; init; }
    public string Untouched { get; init; } = "";
    public string DeckDigest { get; init; } = "";
    public bool Already { get; init; }
    public CardDiffView? Diff { get; init; }
}
