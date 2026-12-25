using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Card;

/// <summary>A-02：核心响应 → Card typed view 的唯一边界；只读 JsonElement，不构造/改写业务 JSON。
/// 结果根不是 JSON object 时返回 null，由页面沿用旧 Err(res) 文案；数组只取 object 条目（复刻旧跳过非 object 的语义）。</summary>
public static class CardViewParser
{
    public static CardListView? List(CoreResponse response)
    {
        var root = CardJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var view = new CardListView { Count = CardJson.Read(r, "count") };
        foreach (var el in CardJson.ObjectItems(r, "decks")) view.Decks.Add(ParseListDeck(el));
        return view;
    }

    public static CardRuleView? Rule(CoreResponse response)
    {
        var root = CardJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var rule = CardJson.Object(r, "rule");
        return new CardRuleView
        {
            Id = CardJson.Read(r, "id"),
            Builtin = CardJson.Read(r, "builtin"),
            Rule = new CardRuleDetailView
            {
                Order = CardJson.Read(rule, "order"),
                Cover = CardJson.Read(rule, "cover"),
                Body = CardJson.Read(rule, "body"),
                SourceFootnote = CardJson.Read(rule, "source_footnote"),
            },
            RuleDigest = CardJson.Read(r, "rule_digest"),
            Valid = CardJson.Read(r, "valid"),
        };
    }

    public static CardDeckView? Show(CoreResponse response)
    {
        var root = CardJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var sourceGraph = CardJson.Object(CardJson.Object(r, "deck"), "source_graph");
        var view = new CardDeckView
        {
            DeckDigest = CardJson.Read(r, "deck_digest"),
            State = CardJson.Read(r, "state"),
            Ready = CardJson.Read(r, "ready"),
            RuleId = CardJson.Read(r, "rule_id"),
            RuleVersion = CardJson.Read(r, "rule_version"),
            RuleDigest = CardJson.Read(r, "rule_digest"),
            RuleChanged = CardJson.Read(r, "rule_changed"),
            SourceVersionDigest = CardJson.Read(r, "source_version_digest"),
            SourceGraphId = CardJson.Read(sourceGraph, "id"),
            Historical = CardJson.Truth(r, "historical"),
            Pending = ParseDiff(CardJson.Object(r, "pending")),
            PendingSummary = ParsePending(CardJson.Object(r, "pending_summary")),
        };
        foreach (var el in CardJson.ObjectItems(r, "cards")) view.Cards.Add(ParseCard(el));
        foreach (var el in CardJson.ObjectItems(r, "issues")) view.Issues.Add(ParseIssue(el));
        return view;
    }

    public static CardDiffView? Diff(CoreResponse response)
    {
        var root = CardJson.Root(response);
        if (root is null) return null;
        return ParseDiff(root);
    }

    public static CardWriteView? Write(CoreResponse response)
    {
        var root = CardJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new CardWriteView
        {
            PreviousDeckDigest = CardJson.Read(r, "previous_deck_digest"),
            ChangedCount = CardJson.ArrayCount(r, "changed"),
            AddedCount = CardJson.ArrayCount(r, "added"),
            RemovedCount = CardJson.ArrayCount(r, "removed"),
            Untouched = CardJson.Read(r, "untouched"),
            DeckDigest = CardJson.Read(r, "deck_digest"),
            Already = CardJson.Truth(r, "already"),
            Diff = ParseDiff(CardJson.Object(r, "diff")),
        };
    }

    private static CardListDeckView ParseListDeck(JsonElement el) => new()
    {
        Id = CardJson.Read(el, "id"),
        Title = CardJson.Read(el, "title"),
        State = CardJson.Read(el, "state"),
        Ready = CardJson.Read(el, "ready"),
        CardCount = CardJson.Read(el, "card_count"),
        Pending = ParsePending(CardJson.Object(el, "pending")),
        DeckDigest = CardJson.Read(el, "deck_digest"),
    };

    private static CardPendingCountsView ParsePending(JsonElement? el) => new()
    {
        Changed = CardJson.Read(el, "changed"),
        Added = CardJson.Read(el, "added"),
        Removed = CardJson.Read(el, "removed"),
        Unchanged = CardJson.Read(el, "unchanged"),
    };

    private static CardItemView ParseCard(JsonElement el)
    {
        var tweak = CardJson.Object(el, "tweak");
        var rationale = CardJson.Object(el, "rationale");
        return new CardItemView
        {
            Id = CardJson.Read(el, "id"),
            Role = CardJson.Read(el, "role"),
            Ordinal = CardJson.Read(el, "ordinal"),
            State = CardJson.Read(el, "state"),
            Title = CardJson.Read(el, "title"),
            Body = CardJson.Read(el, "body"),
            Rationale = new CardRationaleView
            {
                Rule = CardJson.Read(rationale, "rule"),
                RuleId = CardJson.Read(rationale, "rule_id"),
                Basis = CardJson.Read(rationale, "basis"),
                Why = CardJson.Read(rationale, "why"),
                Path = CardJson.Read(rationale, "path"),
            },
            Tweak = tweak is null ? null : new CardTweakView
            {
                Title = CardJson.Read(tweak, "title"),
                Body = CardJson.Read(tweak, "body"),
                Prefix = CardJson.Read(tweak, "prefix"),
                Suffix = CardJson.Read(tweak, "suffix"),
                Emphasis = CardJson.Read(tweak, "emphasis"),
                RawJson = CardJson.Compact(tweak.Value),
            },
            TweakDigest = CardJson.Read(el, "tweak_digest"),
            SourceRefs = ParseSourceRefs(el),
            SourceDigest = CardJson.Read(el, "source_digest"),
            BaseDigest = CardJson.Read(el, "base_digest"),
            RenderDigest = CardJson.Read(el, "render_digest"),
        };
    }

    private static CardSourceRefView ParseSourceRef(JsonElement el) => new()
    {
        SourceId = CardJson.Read(el, "source_id"),
        Kind = CardJson.Read(el, "kind"),
        Ref = CardJson.Read(el, "ref"),
        Version = CardJson.Read(el, "version"),
        Digest = CardJson.Read(el, "digest"),
        Path = CardJson.Read(el, "path"),
    };

    private static List<CardSourceRefView> ParseSourceRefs(JsonElement el)
    {
        var list = new List<CardSourceRefView>();
        foreach (var item in CardJson.ObjectItems(el, "source_refs")) list.Add(ParseSourceRef(item));
        return list;
    }

    private static CardIssueView ParseIssue(JsonElement el) => new()
    {
        Code = CardJson.Read(el, "code"),
        Path = CardJson.Read(el, "path"),
        Message = CardJson.Read(el, "message"),
        Fix = CardJson.Read(el, "fix"),
    };

    private static CardDiffView? ParseDiff(JsonElement? node)
    {
        if (node is null || node.Value.ValueKind != JsonValueKind.Object) return null;
        var d = node.Value;
        var view = new CardDiffView
        {
            Summary = ParseSummary(CardJson.Object(d, "summary")),
            DiffDigest = CardJson.Read(d, "diff_digest"),
        };
        foreach (var el in CardJson.ObjectItems(d, "added")) view.Added.Add(ParseDiffCard(el));
        foreach (var el in CardJson.ObjectItems(d, "removed")) view.Removed.Add(ParseDiffCard(el));
        foreach (var el in CardJson.ObjectItems(d, "changed")) view.Changed.Add(ParseDiffChanged(el));
        return view;
    }

    private static CardDiffSummaryView ParseSummary(JsonElement? sm) => new()
    {
        Changed = CardJson.Read(sm, "changed"),
        Added = CardJson.Read(sm, "added"),
        Removed = CardJson.Read(sm, "removed"),
        Unchanged = CardJson.Read(sm, "unchanged"),
    };

    private static CardDiffCardView ParseDiffCard(JsonElement el) => new()
    {
        CardId = CardJson.Read(el, "card_id"),
        Role = CardJson.Read(el, "role"),
        Ordinal = CardJson.Read(el, "ordinal"),
    };

    private static CardDiffChangedView ParseDiffChanged(JsonElement el)
    {
        var before = CardJson.Object(el, "before");
        var after = CardJson.Object(el, "after");
        CardSourceRefView? first = null;
        var refs = CardJson.Property(el, "source_refs");
        if (refs is not null && refs.Value.ValueKind == JsonValueKind.Array && refs.Value.GetArrayLength() > 0)
        {
            var firstEl = refs.Value[0];
            if (firstEl.ValueKind == JsonValueKind.Object) first = ParseSourceRef(firstEl);
        }
        return new CardDiffChangedView
        {
            CardId = CardJson.Read(el, "card_id"),
            Role = CardJson.Read(el, "role"),
            Before = new CardDiffSideView { Title = CardJson.Read(before, "title"), Body = CardJson.Read(before, "body") },
            After = new CardDiffSideView { Title = CardJson.Read(after, "title"), Body = CardJson.Read(after, "body") },
            FirstSourceRef = first,
            BeforeDigest = CardJson.Read(el, "before_digest"),
            AfterDigest = CardJson.Read(el, "after_digest"),
        };
    }
}
