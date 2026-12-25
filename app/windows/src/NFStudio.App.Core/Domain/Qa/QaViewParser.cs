using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Qa;

/// <summary>A-02：QaService 的 CoreResponse → typed view 的唯一边界。
/// 顶层 Result 必须为 JSON 对象（否则 null → 页面沿用旧 Err/失败文案）；
/// 字段级读取与旧页的 S / as 对象 / is 数组 / Count 容错语义一致。只保留对象数组项。</summary>
public static class QaViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        var raw = response.Result?.ToJsonString();
        if (string.IsNullOrEmpty(raw)) return null;
        try
        {
            using var doc = JsonDocument.Parse(raw);
            if (doc.RootElement.ValueKind != JsonValueKind.Object) return null;
            return parse(doc.RootElement);
        }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    public static QaSetListView? List(CoreResponse response) => Read(response, ParseSetList);
    public static QaRuleView? Rule(CoreResponse response) => Read(response, ParseRule);
    public static QaSetView? Show(CoreResponse response) => Read(response, ParseSet);
    public static QaSourceMapView? SourceMap(CoreResponse response) => Read(response, ParseSourceMap);
    public static QaWriteView? Write(CoreResponse response) => Read(response, ParseWrite);

    private static QaSetListView ParseSetList(JsonElement r)
    {
        var sets = new List<QaSetSummary>();
        foreach (var it in QaRead.Array(r, "sets"))
        {
            if (it.ValueKind != JsonValueKind.Object) continue;
            sets.Add(new QaSetSummary
            {
                Id = QaText.Str(it, "id"),
                Title = QaText.Str(it, "title"),
                State = QaText.Str(it, "state"),
                Ready = QaText.Str(it, "ready"),
                ItemCount = QaText.Str(it, "item_count"),
                SetDigest = QaText.Str(it, "set_digest"),
                StatusCounts = ParseStatusCounts(it),
                Pending = ParsePending(it, "pending"),
            });
        }
        return new QaSetListView { Count = QaText.Str(r, "count"), Sets = sets };
    }

    private static QaStatusCounts? ParseStatusCounts(JsonElement owner)
    {
        if (QaRead.Object(owner, "status_counts") is not { } sc) return null;
        return new QaStatusCounts
        {
            Candidate = QaText.Str(sc, "candidate"),
            NeedsReview = QaText.Str(sc, "needs_review"),
            Confirmed = QaText.Str(sc, "confirmed"),
            Deleted = QaText.Str(sc, "deleted"),
        };
    }

    private static QaPending? ParsePending(JsonElement owner, string name)
    {
        if (QaRead.Object(owner, name) is not { } p) return null;
        return new QaPending
        {
            Changed = QaText.Str(p, "changed"),
            Added = QaText.Str(p, "added"),
            Removed = QaText.Str(p, "removed"),
            Unchanged = QaText.Str(p, "unchanged"),
        };
    }

    private static QaRuleView ParseRule(JsonElement r)
    {
        QaRuleBody? body = null;
        if (QaRead.Object(r, "rule") is { } rule)
        {
            body = new QaRuleBody
            {
                Question = QaText.Str(rule, "question"),
                Answer = QaText.Str(rule, "answer"),
                SourceKind = QaText.Str(rule, "source_kind"),
                OnePerSource = QaText.Str(rule, "one_per_source"),
                Status = QaText.Str(rule, "status"),
                MaxItems = QaText.Str(rule, "max_items"),
            };
        }
        return new QaRuleView
        {
            Id = QaText.Str(r, "id"),
            Builtin = QaText.Str(r, "builtin"),
            RuleDigest = QaText.Str(r, "rule_digest"),
            Valid = QaText.Str(r, "valid"),
            Rule = body,
        };
    }

    private static QaSetView ParseSet(JsonElement r)
    {
        var issues = new List<QaIssue>();
        foreach (var i in QaRead.Array(r, "issues"))
            if (i.ValueKind == JsonValueKind.Object) issues.Add(ParseIssue(i));
        var items = new List<QaItemView>();
        foreach (var it in QaRead.Array(r, "items"))
            if (it.ValueKind == JsonValueKind.Object) items.Add(ParseItem(it));
        var sourceGraphId = "";
        if (QaRead.Object(r, "set") is { } set && QaRead.Object(set, "source_graph") is { } sg)
            sourceGraphId = QaText.Str(sg, "id");
        return new QaSetView
        {
            SetDigest = QaText.Str(r, "set_digest"),
            State = QaText.Str(r, "state"),
            Ready = QaText.Str(r, "ready"),
            RuleId = QaText.Str(r, "rule_id"),
            RuleVersion = QaText.Str(r, "rule_version"),
            RuleDigest = QaText.Str(r, "rule_digest"),
            RuleChanged = QaText.Str(r, "rule_changed"),
            EffectiveStatusCounts = QaText.Str(r, "effective_status_counts"),
            Historical = QaText.StrictTrue(r, "historical"),
            SourceGraphId = sourceGraphId,
            PendingSummary = ParsePending(r, "pending_summary"),
            Pending = ParsePending(r, "pending"),
            Issues = issues,
            Items = items,
        };
    }

    private static QaIssue ParseIssue(JsonElement i) => new()
    {
        Code = QaText.Str(i, "code"),
        Path = QaText.Str(i, "path"),
        Message = QaText.Str(i, "message"),
        Fix = QaText.Str(i, "fix"),
    };

    private static QaItemView ParseItem(JsonElement o)
    {
        var refs = new List<QaSourceRef>();
        foreach (var r in QaRead.Array(o, "source_refs"))
        {
            if (r.ValueKind != JsonValueKind.Object) continue;
            refs.Add(new QaSourceRef
            {
                SourceId = QaText.Str(r, "source_id"),
                Kind = QaText.Str(r, "kind"),
                Ref = QaText.Str(r, "ref"),
                Version = QaText.Str(r, "version"),
                Digest = QaText.Str(r, "digest"),
                Path = QaText.Str(r, "path"),
                Locator = QaText.Str(r, "locator"),
                Quote = QaText.Str(r, "quote"),
            });
        }
        return new QaItemView
        {
            QaId = QaText.Str(o, "qa_id"),
            State = QaText.Str(o, "state"),
            Question = QaText.Str(o, "question"),
            Answer = QaText.Str(o, "answer"),
            Ordinal = QaText.Str(o, "ordinal"),
            Status = QaText.Str(o, "status"),
            EffectiveStatus = QaText.Str(o, "effective_status"),
            ItemDigest = QaText.Str(o, "item_digest"),
            EditsCount = QaText.Str(o, "edits_count"),
            HistoryCount = QaText.Str(o, "history_count"),
            Edits = QaText.Str(o, "edits"),
            History = QaText.Str(o, "history"),
            SourceRefs = refs,
        };
    }

    private static QaSourceMapView ParseSourceMap(JsonElement r)
    {
        var bySource = new List<QaSourceEntry>();
        foreach (var b in QaRead.Array(r, "by_source"))
        {
            if (b.ValueKind != JsonValueKind.Object) continue;
            bySource.Add(new QaSourceEntry
            {
                State = QaText.Str(b, "state"),
                SourceId = QaText.Str(b, "source_id"),
                Count = QaText.Str(b, "count"),
                Ref = QaText.Str(b, "ref"),
                RecordedDigest = QaText.Str(b, "recorded_digest"),
                CurrentDigest = QaText.Str(b, "current_digest"),
                Path = QaText.Str(b, "path"),
                Locator = QaText.Str(b, "locator"),
                Items = ParseMapItems(b),
            });
        }
        var missing = new List<QaMissingSource>();
        foreach (var mm in QaRead.Array(r, "missing"))
        {
            if (mm.ValueKind != JsonValueKind.Object) continue;
            missing.Add(new QaMissingSource
            {
                SourceId = QaText.Str(mm, "source_id"),
                Reason = QaText.Str(mm, "reason"),
                Message = QaText.Str(mm, "message"),
                Items = ParseMapItems(mm),
            });
        }
        return new QaSourceMapView
        {
            State = QaText.Str(r, "state"),
            ItemCount = QaText.Str(r, "item_count"),
            SourceCount = QaText.Str(r, "source_count"),
            LinkCount = QaText.Str(r, "link_count"),
            MapDigest = QaText.Str(r, "map_digest"),
            MissingCount = QaRead.ArrayCount(r, "missing"),
            BySource = bySource,
            Missing = missing,
        };
    }

    private static List<QaMapItem> ParseMapItems(JsonElement owner)
    {
        var items = new List<QaMapItem>();
        foreach (var mi in QaRead.Array(owner, "items"))
        {
            if (mi.ValueKind != JsonValueKind.Object) continue;
            items.Add(new QaMapItem
            {
                QaId = QaText.Str(mi, "qa_id"),
                Status = QaText.Str(mi, "status"),
                EffectiveStatus = QaText.Str(mi, "effective_status"),
                Question = QaText.Str(mi, "question"),
                Path = QaText.Str(mi, "path"),
            });
        }
        return items;
    }

    private static QaWriteView ParseWrite(JsonElement r) => new()
    {
        PreviousSetDigest = QaText.Str(r, "previous_set_digest"),
        Untouched = QaText.Str(r, "untouched"),
        SetDigest = QaText.Str(r, "set_digest"),
        ChangedCount = QaRead.ArrayCount(r, "changed"),
        AddedCount = QaRead.ArrayCount(r, "added"),
        RemovedCount = QaRead.ArrayCount(r, "removed"),
        Already = QaText.StrictTrue(r, "already"),
    };
}
