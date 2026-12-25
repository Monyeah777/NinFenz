using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.AiActions;

/// <summary>A-02：AiActionsService 的 CoreResponse → typed view 的唯一边界。
/// 形状不符（result 不是 JSON 对象/不可解析）返回 null，由页面沿用旧的通用 Err 文案；
/// 字段级读取与旧页面的 S / as 对象 / is 数组 容错语义一致。</summary>
public static class AiActionsViewParser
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

    public static AiActionKindsView? Kinds(CoreResponse response) => Read(response, ParseKinds);
    public static AiActionView? Action(CoreResponse response) => Read(response, ParseAction);
    public static AiActionSessionsView? Sessions(CoreResponse response) => Read(response, ParseSessions);
    public static AiActionJournalView? Journal(CoreResponse response) => Read(response, ParseJournal);
    public static AiActionReplayView? Replay(CoreResponse response) => Read(response, ParseReplay);
    public static AiActionVerifyView? Verify(CoreResponse response) => Read(response, ParseVerify);
    public static AiActionSessionUndoView? SessionUndo(CoreResponse response) => Read(response, ParseSessionUndo);

    private static AiActionKindsView ParseKinds(JsonElement r)
    {
        var kinds = new List<AiActionKind>();
        foreach (var k in AiActionsRead.Array(r, "kinds"))
        {
            if (k.ValueKind != JsonValueKind.Object) continue;
            kinds.Add(new AiActionKind
            {
                Kind = AiActionsText.Str(k, "kind"),
                Mutating = AiActionsText.Bool(k, "mutating"),
                RequiredArgsRaw = AiActionsText.RawOr(k, "required_args", "[]"),
                OptionalArgsRaw = AiActionsText.RawOr(k, "optional_args", "[]"),
                Description = AiActionsText.Str(k, "description"),
            });
        }
        return new AiActionKindsView
        {
            Count = AiActionsText.Str(r, "count"),
            KindsDigest = AiActionsText.Str(r, "kinds_digest"),
            Kinds = kinds,
        };
    }

    private static AiActionView ParseAction(JsonElement r)
    {
        var events = new List<AiActionEvent>();
        foreach (var e in AiActionsRead.Array(r, "events"))
        {
            if (e.ValueKind != JsonValueKind.Object) continue;
            events.Add(new AiActionEvent
            {
                Seq = AiActionsText.Str(e, "seq"),
                Event = AiActionsText.Str(e, "event"),
                At = AiActionsText.Str(e, "at"),
                By = AiActionsText.Str(e, "by"),
            });
        }
        return new AiActionView
        {
            ActionId = AiActionsText.Str(r, "action_id"),
            HasActionId = AiActionsRead.Present(r, "action_id"),
            Kind = AiActionsText.Str(r, "kind"),
            Status = AiActionsText.Str(r, "status"),
            Journaled = AiActionsText.Str(r, "journaled"),
            ReadOnlyText = AiActionsText.Str(r, "read_only"),
            ReadOnly = AiActionsText.Bool(r, "read_only"),
            SessionId = AiActionsText.Str(r, "session_id"),
            HasSessionId = AiActionsRead.Present(r, "session_id"),
            Seq = AiActionsText.Str(r, "seq"),
            Target = AiActionsRead.Object(r, "target") is { } t
                ? new AiActionTarget { Path = AiActionsText.Str(t, "path") }
                : null,
            Actor = AiActionsRead.Object(r, "actor") is { } a
                ? new AiActionActor { Agent = AiActionsText.Str(a, "agent"), Model = AiActionsText.Str(a, "model") }
                : null,
            By = AiActionsText.Str(r, "by"),
            Preview = AiActionsRead.Object(r, "preview") is { } pv ? ParsePreview(pv) : null,
            ResultDigest = AiActionsText.Str(r, "result_digest"),
            Result = AiActionsRead.Object(r, "result") is { } res ? ParseResult(res) : null,
            RedoCount = AiActionsText.Str(r, "redo_count"),
            Already = AiActionsText.Str(r, "already"),
            Events = events,
            RejectionReason = AiActionsText.Str(r, "rejection_reason"),
        };
    }

    private static AiActionPreview ParsePreview(JsonElement pv)
    {
        var affected = new List<AiActionAffected>();
        foreach (var a in AiActionsRead.Array(pv, "affected"))
        {
            if (a.ValueKind != JsonValueKind.Object) continue;
            affected.Add(new AiActionAffected
            {
                Kind = AiActionsText.Str(a, "kind"),
                Id = AiActionsText.Str(a, "id"),
                Op = AiActionsText.Str(a, "op"),
                Path = AiActionsText.Str(a, "path"),
                BeforeDigest = AiActionsText.Str(a, "before_digest"),
                AfterDigest = AiActionsText.Str(a, "after_digest"),
            });
        }
        return new AiActionPreview
        {
            BeforeDigest = AiActionsText.Str(pv, "before_digest"),
            AfterDigest = AiActionsText.Str(pv, "after_digest"),
            Summary = AiActionsText.Str(pv, "summary"),
            Diff = AiActionsRead.Object(pv, "diff") is { } d ? ParseDiff(d) : null,
            Affected = affected,
        };
    }

    private static AiActionDiff ParseDiff(JsonElement d)
    {
        var hunks = new List<AiActionDiffHunk>();
        foreach (var h in AiActionsRead.Array(d, "hunks"))
        {
            if (h.ValueKind != JsonValueKind.Object) continue;
            hunks.Add(ParseHunk(h));
        }
        AiActionDiffStats? stats = AiActionsRead.Object(d, "stats") is { } st
            ? new AiActionDiffStats
            {
                Added = AiActionsText.Str(st, "added"),
                Removed = AiActionsText.Str(st, "removed"),
                Equal = AiActionsText.Str(st, "equal"),
            }
            : null;
        return new AiActionDiff
        {
            Algorithm = AiActionsText.Str(d, "algorithm"),
            Exact = AiActionsText.Str(d, "exact"),
            Changed = AiActionsText.Str(d, "changed"),
            BeforeDigest = AiActionsText.Str(d, "before_digest"),
            AfterDigest = AiActionsText.Str(d, "after_digest"),
            Stats = stats,
            Hunks = hunks,
        };
    }

    private static AiActionDiffHunk ParseHunk(JsonElement h)
    {
        var lines = new List<AiActionDiffLine>();
        foreach (var ln in AiActionsRead.Array(h, "lines"))
        {
            if (ln.ValueKind != JsonValueKind.Object) continue;
            lines.Add(new AiActionDiffLine { Op = AiActionsText.Str(ln, "op"), Text = AiActionsText.Str(ln, "text") });
        }
        return new AiActionDiffHunk
        {
            AStart = AiActionsText.Str(h, "a_start"),
            ACount = AiActionsText.Str(h, "a_count"),
            BStart = AiActionsText.Str(h, "b_start"),
            BCount = AiActionsText.Str(h, "b_count"),
            Lines = lines,
        };
    }

    private static AiActionResult ParseResult(JsonElement res)
    {
        var hits = new List<AiActionQueryHit>();
        foreach (var h in AiActionsRead.Array(res, "hits"))
        {
            if (h.ValueKind != JsonValueKind.Object) continue;
            hits.Add(new AiActionQueryHit
            {
                Kind = AiActionsText.Str(h, "kind"),
                Id = AiActionsText.Str(h, "id"),
                Path = AiActionsText.Str(h, "path"),
                Excerpt = AiActionsText.Str(h, "excerpt"),
            });
        }
        return new AiActionResult
        {
            Query = AiActionsText.Str(res, "query"),
            Total = AiActionsText.Str(res, "total"),
            Count = AiActionsText.Str(res, "count"),
            Truncated = AiActionsText.Str(res, "truncated"),
            Hits = hits,
            Valid = AiActionsText.Str(res, "valid"),
            SummaryRaw = AiActionsText.RawOr(res, "summary", "{}"),
            Issues = ParseIssues(res),
        };
    }

    private static List<AiActionIssue> ParseIssues(JsonElement parent)
    {
        var issues = new List<AiActionIssue>();
        foreach (var i in AiActionsRead.Array(parent, "issues"))
        {
            if (i.ValueKind != JsonValueKind.Object) continue;
            issues.Add(new AiActionIssue
            {
                Code = AiActionsText.Str(i, "code"),
                Path = AiActionsText.Str(i, "path"),
                Message = AiActionsText.Str(i, "message"),
                Fix = AiActionsText.Str(i, "fix"),
            });
        }
        return issues;
    }

    private static AiActionSessionsView ParseSessions(JsonElement r)
    {
        var sessions = new List<AiActionSessionSummary>();
        foreach (var s in AiActionsRead.Array(r, "sessions"))
        {
            if (s.ValueKind != JsonValueKind.Object) continue;
            sessions.Add(ParseSessionSummary(s));
        }
        var invalid = new List<AiActionSessionInvalid>();
        foreach (var i in AiActionsRead.Array(r, "invalid"))
        {
            if (i.ValueKind != JsonValueKind.Object) continue;
            invalid.Add(ParseSessionInvalid(i));
        }
        return new AiActionSessionsView
        {
            Count = AiActionsText.Str(r, "count"),
            InvalidCount = AiActionsRead.ArrayCount(r, "invalid"),
            SessionsDigest = AiActionsText.Str(r, "sessions_digest"),
            Sessions = sessions,
            Invalid = invalid,
        };
    }

    private static AiActionSessionSummary ParseSessionSummary(JsonElement s) => new()
    {
        SessionId = AiActionsText.Str(s, "session_id"),
        EntryCount = AiActionsText.Str(s, "entry_count"),
        ActionCount = AiActionsText.Str(s, "action_count"),
        Previewed = AiActionsText.Str(s, "previewed"),
        Applied = AiActionsText.Str(s, "applied"),
        Undone = AiActionsText.Str(s, "undone"),
        Rejected = AiActionsText.Str(s, "rejected"),
        UpdatedAt = AiActionsText.Str(s, "updated_at"),
    };

    private static AiActionSessionInvalid ParseSessionInvalid(JsonElement i) => new()
    {
        Path = AiActionsText.Str(i, "path"),
        Code = AiActionsText.Str(i, "code"),
        Message = AiActionsText.Str(i, "message"),
        Fix = AiActionsText.Str(i, "fix"),
    };

    private static AiActionJournalView ParseJournal(JsonElement r)
    {
        var entries = new List<AiActionJournalEntry>();
        foreach (var en in AiActionsRead.Array(r, "entries"))
        {
            if (en.ValueKind != JsonValueKind.Object) continue;
            entries.Add(new AiActionJournalEntry
            {
                Seq = AiActionsText.Str(en, "seq"),
                Event = AiActionsText.Str(en, "event"),
                ActionId = AiActionsText.Str(en, "action_id"),
                At = AiActionsText.Str(en, "at"),
                By = AiActionsText.Str(en, "by"),
                PrevDigest = AiActionsText.Str(en, "prev_digest"),
                EntryDigest = AiActionsText.Str(en, "entry_digest"),
            });
        }
        return new AiActionJournalView
        {
            SessionId = AiActionsText.Str(r, "session_id"),
            EntryCount = AiActionsRead.ArrayCount(r, "entries"),
            HeadDigest = AiActionsText.Str(r, "head_digest"),
            JournalDigest = AiActionsText.Str(r, "journal_digest"),
            Entries = entries,
        };
    }

    private static AiActionReplayView ParseReplay(JsonElement r)
    {
        var steps = new List<AiActionReplayStep>();
        foreach (var st in AiActionsRead.Array(r, "steps"))
        {
            if (st.ValueKind != JsonValueKind.Object) continue;
            steps.Add(ParseReplayStep(st));
        }
        var states = new List<AiActionReplayState>();
        foreach (var s in AiActionsRead.Array(r, "states"))
        {
            if (s.ValueKind != JsonValueKind.Object) continue;
            states.Add(ParseReplayState(s));
        }
        return new AiActionReplayView
        {
            SessionId = AiActionsText.Str(r, "session_id"),
            ToSeq = AiActionsText.Str(r, "to_seq"),
            TotalSeq = AiActionsText.Str(r, "total_seq"),
            Ok = AiActionsText.Str(r, "ok"),
            ReplayDigest = AiActionsText.Str(r, "replay_digest"),
            Steps = steps,
            States = states,
            Issues = ParseIssues(r),
        };
    }

    private static AiActionReplayStep ParseReplayStep(JsonElement st) => new()
    {
        Seq = AiActionsText.Str(st, "seq"),
        Event = AiActionsText.Str(st, "event"),
        ActionId = AiActionsText.Str(st, "action_id"),
        TargetPath = AiActionsText.Str(st, "target_path"),
        StateDigest = AiActionsText.Str(st, "state_digest"),
    };

    private static AiActionReplayState ParseReplayState(JsonElement s) => new()
    {
        Path = AiActionsText.Str(s, "path"),
        ReplayedDigest = AiActionsText.Str(s, "replayed_digest"),
        LiveDigest = AiActionsText.Str(s, "live_digest"),
        MatchesLive = AiActionsText.Str(s, "matches_live"),
        MatchesJournal = AiActionsText.Str(s, "matches_journal"),
    };

    private static AiActionVerifyView ParseVerify(JsonElement r) => new()
    {
        Ok = AiActionsText.Str(r, "ok"),
        CheckedSessions = AiActionsText.Str(r, "checked_sessions"),
        CheckedEntries = AiActionsText.Str(r, "checked_entries"),
        VerifyDigest = AiActionsText.Str(r, "verify_digest"),
        Issues = ParseIssues(r),
    };

    private static AiActionSessionUndoView ParseSessionUndo(JsonElement r)
    {
        var states = new List<AiActionRestoredState>();
        foreach (var s in AiActionsRead.Array(r, "restored_states"))
        {
            if (s.ValueKind != JsonValueKind.Object) continue;
            states.Add(new AiActionRestoredState
            {
                Path = AiActionsText.Str(s, "path"),
                Digest = AiActionsText.Str(s, "digest"),
            });
        }
        return new AiActionSessionUndoView
        {
            SessionId = AiActionsText.Str(r, "session_id"),
            ToSeq = AiActionsText.Str(r, "to_seq"),
            Changed = AiActionsText.Str(r, "changed"),
            Already = AiActionsText.Str(r, "already"),
            EntriesAppended = AiActionsText.Str(r, "entries_appended"),
            ReceiptDigest = AiActionsText.Str(r, "receipt_digest"),
            UndoneActionIdsRaw = AiActionsText.RawOr(r, "undone_action_ids", "[]"),
            RestoredStates = states,
        };
    }
}
