using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Candidates;

/// <summary>A-02：核心响应 -> typed view 的唯一边界；结果不是 JSON object 或不可解析时返回 null，
/// 由页面沿用旧的通用 Err 文案。只读 JsonElement，不构造/改写业务 JSON。</summary>
public static class CandidatesViewParser
{
    public static CandidateSubmitView? Submit(CoreResponse response)
    {
        using var doc = Parse(response);
        if (doc is null) return null;
        var r = doc.RootElement;
        return new CandidateSubmitView(
            CandidateText.Read(r, "batch_id"), CandidateText.Read(r, "batch_digest"),
            CandidateText.RawValue(r, "candidate_ids", "[]"), CandidateText.Read(r, "already"),
            CandidateText.Read(r, "changed"), CandidateText.Read(r, "receipt_digest"),
            Object(r, "batch") is { } b ? ParseBatch(b) : null);
    }

    public static CandidateListView? List(CoreResponse response)
    {
        using var doc = Parse(response);
        if (doc is null) return null;
        var r = doc.RootElement;
        var candidates = new List<CandidateListItem>();
        if (Array(r, "candidates") is { } ca)
            foreach (var c in ca.EnumerateArray())
            {
                if (c.ValueKind != JsonValueKind.Object) continue;
                candidates.Add(new CandidateListItem(
                    CandidateText.Read(c, "candidate_id"), CandidateText.Read(c, "status"),
                    CandidateText.Read(c, "revision"), CandidateText.Read(c, "batch_id"),
                    CandidateText.Read(c, "target_path"), CandidateText.Read(c, "provider"),
                    CandidateText.Read(c, "model_name"), CandidateText.Read(c, "label")));
            }
        var invalid = new List<CandidateInvalid>();
        if (Array(r, "invalid") is { } ia)
            foreach (var i in ia.EnumerateArray())
            {
                if (i.ValueKind != JsonValueKind.Object) continue;
                invalid.Add(new CandidateInvalid(CandidateText.Read(i, "path"),
                    CandidateText.Read(i, "code"), CandidateText.Read(i, "message")));
            }
        return new CandidateListView(CandidateText.Read(r, "count"), CandidateText.Read(r, "list_digest"),
            CandidateText.Read(r, "root"), candidates, invalid);
    }

    public static CandidateShowView? Show(CoreResponse response)
    {
        using var doc = Parse(response);
        if (doc is null) return null;
        var r = doc.RootElement;
        CandidateItem? candidate = null;
        if (Object(r, "candidate") is { } c) candidate = ParseItem(c);
        CandidateDiff? diff = null;
        if (Object(r, "diff") is { } d) diff = ParseDiff(d);
        CandidateAcceptance? acceptance = null;
        if (Object(r, "acceptance") is { } ac)
            acceptance = new CandidateAcceptance(CandidateText.Read(ac, "acceptance_id"),
                CandidateText.Read(ac, "acceptance_digest"), CandidateText.Read(ac, "applied_digest"));
        CandidateTarget? target = null;
        if (Object(r, "target") is { } t) target = ParseTarget(t);
        CandidateBatch? batch = null;
        if (Object(r, "batch") is { } b) batch = ParseBatch(b);
        return new CandidateShowView(
            CandidateText.Read(r, "kind"), CandidateText.Read(r, "valid"), CandidateText.Truth(r, "valid"),
            ParseIssues(r, "issues"), CandidateText.Read(r, "batch_id"), CandidateText.Read(r, "batch_digest"),
            candidate, diff, ParseHistory(r, "history"), acceptance, CandidateText.Read(r, "acceptance_valid"),
            target, CandidateText.Read(r, "current_target_digest"), batch, CandidateText.Read(r, "show_digest"));
    }

    public static CandidateDiffView? Diff(CoreResponse response)
    {
        using var doc = Parse(response);
        if (doc is null) return null;
        var r = doc.RootElement;
        var hasAfter = false;
        var after = "";
        if (r.ValueKind == JsonValueKind.Object && r.TryGetProperty("after", out var afterEl))
        {
            hasAfter = afterEl.ValueKind != JsonValueKind.Null;
            after = CandidateText.NodeText(afterEl);
        }
        CandidateDiff? diff = null;
        if (Object(r, "diff") is { } d) diff = ParseDiff(d);
        return new CandidateDiffView(
            CandidateText.Read(r, "candidate_id"), CandidateText.Read(r, "target_path"),
            CandidateText.Read(r, "status"), CandidateText.Read(r, "revision"),
            CandidateText.Read(r, "changed"), CandidateText.Read(r, "stale"), CandidateText.Truth(r, "stale"),
            CandidateText.Read(r, "baseline_digest"), CandidateText.Read(r, "after_digest"),
            CandidateText.Read(r, "current_target_digest"), CandidateText.Read(r, "before"),
            hasAfter, after, CandidateText.Read(r, "diff_digest"), diff);
    }

    public static CandidateVerifyView? Verify(CoreResponse response)
    {
        using var doc = Parse(response);
        if (doc is null) return null;
        var r = doc.RootElement;
        var batches = new List<CandidateVerifyBatch>();
        if (Array(r, "batches") is { } ba)
            foreach (var b in ba.EnumerateArray())
            {
                if (b.ValueKind != JsonValueKind.Object) continue;
                var items = new List<CandidateVerifyItem>();
                if (Array(b, "items") is { } ia)
                    foreach (var it in ia.EnumerateArray())
                    {
                        if (it.ValueKind != JsonValueKind.Object) continue;
                        items.Add(new CandidateVerifyItem(CandidateText.Read(it, "candidate_id"),
                            CandidateText.Read(it, "status"), CandidateText.Read(it, "valid"),
                            CandidateText.Read(it, "item_digest_match"), CandidateText.Read(it, "target_matches_baseline"),
                            CandidateText.Read(it, "target_matches_applied"), CandidateText.Read(it, "acceptance_ok")));
                    }
                batches.Add(new CandidateVerifyBatch(CandidateText.Read(b, "batch_id"), CandidateText.Read(b, "valid"),
                    CandidateText.Read(b, "batch_digest_match"), CandidateText.Read(b, "path"), items));
            }
        return new CandidateVerifyView(CandidateText.Read(r, "ok"), CandidateText.Read(r, "checked"),
            CandidateText.Read(r, "verify_digest"), batches, ParseIssues(r, "issues"));
    }

    public static CandidateAcceptView? Accept(CoreResponse response)
    {
        using var doc = Parse(response);
        if (doc is null) return null;
        var r = doc.RootElement;
        CandidateItem? candidate = null;
        if (Object(r, "candidate") is { } c) candidate = ParseItem(c);
        CandidateDiff? diff = null;
        if (Object(r, "diff") is { } d) diff = ParseDiff(d);
        CandidateTarget? target = null;
        if (Object(r, "target") is { } t) target = ParseTarget(t);
        return new CandidateAcceptView(
            CandidateText.Read(r, "ok"), CandidateText.Truth(r, "ok"), ParseIssues(r, "issues"), candidate,
            CandidateText.Read(r, "acceptance_id"), CandidateText.Read(r, "acceptance_digest"),
            CandidateText.Read(r, "acceptance_path"), CandidateText.Read(r, "applied_digest"),
            CandidateText.Read(r, "already"), CandidateText.Read(r, "changed"),
            CandidateText.Read(r, "receipt_digest"), diff, CandidateText.Read(r, "candidate_id"), target,
            CandidateText.Read(r, "status"), CandidateText.Read(r, "applied"), CandidateText.Read(r, "batch_digest"));
    }

    public static CandidateRejectView? Reject(CoreResponse response)
    {
        using var doc = Parse(response);
        if (doc is null) return null;
        var r = doc.RootElement;
        CandidateItem? candidate = null;
        if (Object(r, "candidate") is { } c) candidate = ParseItem(c);
        return new CandidateRejectView(candidate, CandidateText.Read(r, "candidate_id"),
            CandidateText.Read(r, "status"), CandidateText.Read(r, "already"),
            CandidateText.Read(r, "changed"), CandidateText.Read(r, "receipt_digest"));
    }

    public static CandidateReviseView? Revise(CoreResponse response)
    {
        using var doc = Parse(response);
        if (doc is null) return null;
        var r = doc.RootElement;
        CandidateItem? candidate = null;
        if (Object(r, "candidate") is { } c) candidate = ParseItem(c);
        CandidateDiff? diff = null;
        if (Object(r, "diff") is { } d) diff = ParseDiff(d);
        return new CandidateReviseView(candidate, diff, CandidateText.Read(r, "candidate_id"),
            CandidateText.Read(r, "status"), CandidateText.Read(r, "revision"),
            CandidateText.Read(r, "history_count"), CandidateText.Read(r, "already"),
            CandidateText.Read(r, "changed"), CandidateText.Read(r, "receipt_digest"));
    }

    public static CandidateDiscardView? Discard(CoreResponse response)
    {
        using var doc = Parse(response);
        if (doc is null) return null;
        var r = doc.RootElement;
        return new CandidateDiscardView(CandidateText.Read(r, "batch_id"),
            CandidateText.RawValue(r, "discarded_ids", "[]"), CandidateText.RawValue(r, "kept_ids", "[]"),
            CandidateText.RawValue(r, "accepted_ids", "[]"), CandidateText.Read(r, "already"),
            CandidateText.Read(r, "changed"), CandidateText.Read(r, "batch_digest"));
    }

    private static JsonDocument? Parse(CoreResponse response)
    {
        var text = response.Result?.ToJsonString();
        if (string.IsNullOrEmpty(text)) return null;
        try
        {
            var doc = JsonDocument.Parse(text);
            if (doc.RootElement.ValueKind == JsonValueKind.Object) return doc;
            doc.Dispose();
            return null;
        }
        catch (JsonException) { return null; }
        catch (ArgumentException) { return null; }
    }

    private static JsonElement? Object(JsonElement parent, string name) =>
        parent.ValueKind == JsonValueKind.Object && parent.TryGetProperty(name, out var value) &&
        value.ValueKind == JsonValueKind.Object
            ? value
            : null;

    private static JsonElement? Array(JsonElement parent, string name) =>
        parent.ValueKind == JsonValueKind.Object && parent.TryGetProperty(name, out var value) &&
        value.ValueKind == JsonValueKind.Array
            ? value
            : null;

    private static int ArrayLength(JsonElement parent, string name) =>
        Array(parent, name) is { } arr ? arr.GetArrayLength() : 0;

    private static CandidateTarget ParseTarget(JsonElement t) =>
        new(CandidateText.Read(t, "path"), CandidateText.Read(t, "baseline_digest"),
            CandidateText.Read(t, "baseline_bytes"));

    private static CandidateDiff ParseDiff(JsonElement d)
    {
        CandidateDiffStats? stats = null;
        if (Object(d, "stats") is { } st)
            stats = new CandidateDiffStats(CandidateText.Read(st, "added"),
                CandidateText.Read(st, "removed"), CandidateText.Read(st, "equal"));
        var hunks = new List<CandidateDiffHunk>();
        if (Array(d, "hunks") is { } hs)
            foreach (var h in hs.EnumerateArray())
            {
                if (h.ValueKind != JsonValueKind.Object) continue;
                var lines = new List<CandidateDiffLine>();
                if (Array(h, "lines") is { } ls)
                    foreach (var l in ls.EnumerateArray())
                        if (l.ValueKind == JsonValueKind.Object)
                            lines.Add(new CandidateDiffLine(CandidateText.Read(l, "op"), CandidateText.Read(l, "text")));
                hunks.Add(new CandidateDiffHunk(CandidateText.Read(h, "a_start"), CandidateText.Read(h, "a_count"),
                    CandidateText.Read(h, "b_start"), CandidateText.Read(h, "b_count"), lines));
            }
        return new CandidateDiff(CandidateText.Read(d, "algorithm"), CandidateText.Read(d, "exact"),
            CandidateText.Read(d, "changed"), CandidateText.Read(d, "before_digest"),
            CandidateText.Read(d, "after_digest"), stats, hunks);
    }

    private static List<CandidateIssue> ParseIssues(JsonElement parent, string name)
    {
        var list = new List<CandidateIssue>();
        if (Array(parent, name) is not { } arr) return list;
        foreach (var el in arr.EnumerateArray())
        {
            if (el.ValueKind != JsonValueKind.Object) continue;
            list.Add(new CandidateIssue(CandidateText.Read(el, "rule_id"), CandidateText.Read(el, "severity"),
                CandidateText.Read(el, "code"), CandidateText.Read(el, "path"),
                CandidateText.Read(el, "message"), CandidateText.Read(el, "fix")));
        }
        return list;
    }

    private static CandidateHistoryEntry ParseHistoryEntry(JsonElement h) =>
        new(CandidateText.Read(h, "revision"), CandidateText.Read(h, "status"),
            CandidateText.Read(h, "output_digest"), CandidateText.Read(h, "archived_at"),
            CandidateText.Read(h, "archived_by"), CandidateText.Read(h, "reason"));

    private static List<CandidateHistoryEntry> ParseHistory(JsonElement parent, string name)
    {
        var list = new List<CandidateHistoryEntry>();
        if (Array(parent, name) is not { } arr) return list;
        foreach (var el in arr.EnumerateArray())
            if (el.ValueKind == JsonValueKind.Object) list.Add(ParseHistoryEntry(el));
        return list;
    }

    private static CandidateOrigin ParseOrigin(JsonElement o)
    {
        var modelJson = "null";
        if (o.TryGetProperty("model", out var m) && m.ValueKind == JsonValueKind.Object)
            modelJson = CandidateText.RawOrFallback(m, "null");
        var inputRefs = "[]";
        if (o.TryGetProperty("input_refs", out var ir) &&
            ir.ValueKind is not (JsonValueKind.Null or JsonValueKind.Undefined))
            inputRefs = CandidateText.RawOrFallback(ir, "[]");
        return new CandidateOrigin(CandidateText.Read(o, "actor"), CandidateText.Read(o, "provider"),
            modelJson, CandidateText.Read(o, "context_digest"), CandidateText.Read(o, "session"), inputRefs);
    }

    private static CandidateBatch ParseBatch(JsonElement b)
    {
        CandidateTarget? target = null;
        if (Object(b, "target") is { } t) target = ParseTarget(t);
        CandidateOrigin? origin = null;
        if (Object(b, "origin") is { } o) origin = ParseOrigin(o);
        var items = new List<CandidateItem>();
        string? firstId = null;
        if (Array(b, "items") is { } ia)
        {
            var index = 0;
            foreach (var el in ia.EnumerateArray())
            {
                if (el.ValueKind == JsonValueKind.Object)
                {
                    if (index == 0) firstId = CandidateText.Read(el, "candidate_id");
                    items.Add(ParseItem(el));
                }
                index++;
            }
        }
        return new CandidateBatch(CandidateText.Read(b, "batch_id"), CandidateText.Read(b, "status"),
            CandidateText.Read(b, "batch_digest"), target, origin, items, firstId);
    }

    private static CandidateItem ParseItem(JsonElement it)
    {
        CandidateValidation? validation = null;
        if (Object(it, "validation") is { } val)
            validation = new CandidateValidation(CandidateText.Read(val, "valid"),
                CandidateText.Read(val, "task_checked"), CandidateText.Read(val, "task_id"),
                CandidateText.Read(val, "task_digest"), ArrayLength(val, "issues"), ArrayLength(val, "checks"),
                ParseIssues(val, "issues"));
        CandidateDecision? decision = null;
        if (Object(it, "decision") is { } dec)
            decision = new CandidateDecision(CandidateText.Read(dec, "action"), CandidateText.Read(dec, "by"),
                CandidateText.Read(dec, "at"), CandidateText.Read(dec, "reason"));
        CandidateDiff? diff = null;
        if (Object(it, "diff") is { } d) diff = ParseDiff(d);
        return new CandidateItem(CandidateText.Read(it, "candidate_id"), CandidateText.Read(it, "batch_id"),
            CandidateText.Read(it, "label"), CandidateText.Read(it, "status"), CandidateText.Read(it, "revision"),
            CandidateText.Read(it, "output_digest"), CandidateText.Read(it, "after_digest"),
            CandidateText.Read(it, "applied_digest"), CandidateText.Read(it, "item_digest"),
            CandidateText.Read(it, "acceptance_id"), CandidateText.Read(it, "acceptance_digest"),
            CandidateText.Read(it, "accepted_at"), CandidateText.Read(it, "accepted_by"),
            CandidateText.Read(it, "target_path"), CandidateText.Read(it, "provider"),
            CandidateText.Read(it, "model_name"), validation, decision, ParseHistory(it, "history"),
            ArrayLength(it, "history"), diff);
    }
}
