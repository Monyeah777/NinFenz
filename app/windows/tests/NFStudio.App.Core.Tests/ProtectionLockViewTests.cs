using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.ProtectionLock;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ProtectionLockPage typed view / parser / payload / 文案 / ViewModel 边界单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / 严格布尔判读 / as 对象 / is 数组 / ToJsonString / _ids 对齐的读取语义。</summary>
internal static class ProtectionLockViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            TextSemantics(check);
            ListingViews(check);
            ShowViews(check);
            OperationViews(check);
            CheckViews(check);
            PayloadBoundaries(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "ProtectionLockViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static JsonElement El(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private static string LegacyS(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch (InvalidOperationException) { return node.ToJsonString(); }
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        foreach (var json in new[] { "null", "\"hi\"", "12", "1.5", "true", "false", "{\"b\":2,\"a\":1}", "[1,true,\"x\"]", "\"中文\\n\"" })
        {
            check(ProtectionLockJson.NodeText(El(json)) == LegacyS(JsonNode.Parse(json)), "protection text matches legacy S: " + json);
        }
        check(ProtectionLockJson.NodeText(null) == "", "protection text missing null empty");
        var parent = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1},\"z\":null,\"arr\":[]}");
        check(ProtectionLockJson.Text(parent, "a") == "x", "protection field string raw");
        check(ProtectionLockJson.Text(parent, "n") == "3", "protection field number text");
        check(ProtectionLockJson.Text(parent, "b") == "false", "protection field bool text");
        check(ProtectionLockJson.Text(parent, "o") == "{\"k\":1}", "protection field object compact");
        check(ProtectionLockJson.Text(parent, "z") == "", "protection field json null empty");
        check(ProtectionLockJson.Text(parent, "missing") == "", "protection field missing empty");
        check(ProtectionLockJson.Text(El("[]"), "a") == "", "protection field non-object empty");

        check(ProtectionLockJson.IsTrue(El("{\"b\":true}"), "b"), "strict bool true");
        foreach (var json in new[] { "false", "\"true\"", "\"TRUE\"", "1", "0", "null", "{}", "[]" })
        {
            check(!ProtectionLockJson.IsTrue(El("{\"b\":" + json + "}"), "b"), "strict bool only JSON true: " + json);
        }
        check(!ProtectionLockJson.IsTrue(El("{}"), "b"), "strict bool missing false");

        check(ProtectionLockJson.CompactJson(parent, "arr") == "[]", "compact json empty array raw");
        check(ProtectionLockJson.CompactJson(El("{\"v\":[\"a\",\"b\"]}"), "v") == "[\"a\",\"b\"]", "compact json array raw");
        check(ProtectionLockJson.CompactJson(El("{\"v\":\"a\"}"), "v") == "\"a\"", "compact json string keeps quotes");
        check(ProtectionLockJson.CompactJson(El("{\"v\":null}"), "v") == "", "compact json null empty");
        check(ProtectionLockJson.CompactJson(El("{}"), "v") == "", "compact json missing empty");

        check(ProtectionLockJson.Root(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "root missing result null");
        check(ProtectionLockJson.Root(Resp("[]")) is null, "root array null");
        check(ProtectionLockJson.Root(Resp("null")) is null, "root json null null");
        check(ProtectionLockJson.Root(Resp("{\"a\":1}")) is not null, "root object present");
        check(ProtectionLockJson.Object(parent, "o") is not null && ProtectionLockJson.Object(parent, "a") is null, "object helper only objects");
    }

    private const string ListingJson = """
        {
          "schema":"nf-protection-lock-list/1",
          "total":"7","count":3,"active_count":2,"released_count":1,"invalid_count":1,
          "locks":[
            {"id":"pl_0000000000000001",
             "target":{"kind":"field","path":"fields.json","pointer":"/b/c"},
             "digest":"d1","reason":"field final",
             "locked_by":{"id":"human:alice","kind":"human","name":"Alice"},
             "locked_at":"2026-12-18T06:00:00+08:00","status":"active",
             "released_by":null,"released_at":null,"release_reason":null,
             "previous_lock_digests":[],"lock_digest":"ld1","stale":true,
             "current_digest":"cur1","record_path":"protection-locks/pl_0000000000000001.json"},
            {"id":"pl_0000000000000002",
             "target":{"kind":"block","path":"lines.txt","line_start":2,"line_end":3},
             "digest":"d2","reason":"block final","locked_by":{"name":"Bob"},
             "locked_at":"2026-12-18T06:01:00+08:00","status":"active",
             "previous_lock_digests":[],"lock_digest":"ld2","stale":false,
             "current_digest":null,"record_path":"protection-locks/pl_0000000000000002.json"},
            {"id":"pl_0000000000000003",
             "target":{"kind":"slot","path":"slot.json","selector":{"collection":"slots","id":"SLT-01"}},
             "digest":"d3","reason":"slot final","locked_by":"not object",
             "locked_at":"2026-12-18T06:02:00+08:00","status":"released",
             "released_by":{"id":"human:carol","kind":"human","name":"Carol"},
             "released_at":"2026-12-18T06:03:00+08:00","release_reason":"done",
             "previous_lock_digests":["oldld"],"lock_digest":"ld3","stale":"true",
             "current_digest":null,"record_path":"protection-locks/pl_0000000000000003.json"},
            "skip",
            {"id":"pl_0000000000000004","target":"not object","status":"active","stale":false,
             "current_digest":5,"record_path":"protection-locks/pl_0000000000000004.json"}
          ],
          "invalid":[
            {"path":"protection-locks/bad.json","code":"NF-PL-005","message":"被改"},
            null,
            "junk"
          ]
        }
        """;

    private static void ListingViews(Action<bool, string> check)
    {
        var l = ProtectionLockViewParser.Listing(Resp(ListingJson));
        check(l is not null, "listing parsed");
        if (l is null) return;
        check(l.Total == "7" && l.Count == "3" && l.ActiveCount == "2" && l.ReleasedCount == "1" && l.InvalidCount == "1", "listing header counts");
        check(l.Locks.Count == 4, "listing keeps only object lock rows");
        check(l.Invalid.Count == 3, "listing invalid keeps every array entry");

        var a = l.Locks[0];
        check(a.Record.Id == "pl_0000000000000001" && a.Record.Target.Kind == "field" && a.Record.Target.Path == "fields.json" && a.Record.Target.Pointer == "/b/c", "listing field target");
        check(a.Record.Digest == "d1" && a.Record.Reason == "field final" && a.Record.LockedBy.Id == "human:alice" && a.Record.LockedBy.Kind == "human" && a.Record.LockedBy.Name == "Alice", "listing field record");
        check(a.Record.LockedAt == "2026-12-18T06:00:00+08:00" && a.Record.Status == "active" && a.Record.LockDigest == "ld1", "listing field timestamps");
        check(a.Record.ReleasedBy.Name == "" && a.Record.ReleasedAt == "" && a.Record.ReleaseReason == "" && a.Record.PreviousLockDigests == "[]", "listing field empty release fields");
        check(a.Stale && a.CurrentDigest == "cur1" && a.RecordPath == "protection-locks/pl_0000000000000001.json", "listing row stale/current/record_path");

        var b = l.Locks[1];
        check(b.Record.Target.Kind == "block" && b.Record.Target.LineStart == "2" && b.Record.Target.LineEnd == "3", "listing block lines");
        check(b.Record.LockedBy.Name == "Bob" && b.Record.LockedBy.Id == "" && b.Record.LockedBy.Kind == "", "listing principal partial fields");
        check(!b.Stale && b.CurrentDigest == "", "listing stale false and null current_digest empty");

        var c = l.Locks[2];
        check(c.Record.Target.Kind == "slot" && c.Record.Target.SelectorCollection == "slots" && c.Record.Target.SelectorId == "SLT-01", "listing slot selector");
        check(c.Record.Status == "released" && c.Record.ReleasedBy.Name == "Carol" && c.Record.ReleasedAt == "2026-12-18T06:03:00+08:00" && c.Record.ReleaseReason == "done", "listing released record");
        check(c.Record.PreviousLockDigests == "[\"oldld\"]" && c.Record.LockDigest == "ld3", "listing digest chain raw");
        check(c.Record.LockedBy.Name == "", "listing non-object principal defaults empty");
        check(!c.Stale, "listing stale string true is not JSON true");

        var d = l.Locks[3];
        check(d.Record.Id == "pl_0000000000000004" && d.Record.Target.Kind == "" && d.Record.Target.Path == "", "listing non-object target defaults empty");
        check(d.CurrentDigest == "5" && d.Record.Reason == "" && d.Record.LockedBy.Name == "", "listing odd row numeric text and missing reason");
        check(!d.Stale, "listing stale missing false");

        check(l.Invalid[0].Path == "protection-locks/bad.json" && l.Invalid[0].Code == "NF-PL-005" && l.Invalid[0].Message == "被改", "listing invalid fields");
        check(l.Invalid[1].Path == "" && l.Invalid[1].Code == "" && l.Invalid[1].Message == "", "listing invalid null entry empty");
        check(l.Invalid[2].Path == "" && l.Invalid[2].Code == "" && l.Invalid[2].Message == "", "listing invalid junk entry empty");

        Eq(check, ProtectionLockPageText.LockItem(a),
            "pl_0000000000000001 · field fields.json pointer=/b/c · active · STALE(锁外已改) · 原因:field final · 锁定人:Alice",
            "lock item field stale text");
        Eq(check, ProtectionLockPageText.LockItem(b),
            "pl_0000000000000002 · block lines.txt lines=2-3 · active · 原因:block final · 锁定人:Bob",
            "lock item block text");
        Eq(check, ProtectionLockPageText.LockItem(c),
            "pl_0000000000000003 · slot slot.json selector=slots/SLT-01 · released · 已释放 by Carol 原因:done · 原因:slot final · 锁定人:",
            "lock item released text");
        Eq(check, ProtectionLockPageText.LockItem(d),
            "pl_0000000000000004 ·   · active · 原因: · 锁定人:",
            "lock item odd target text");
        Eq(check, ProtectionLockPageText.ListStatus(l),
            "保护锁 total=7 count=3 active=2 released=1 invalid=1" +
            " · INVALID protection-locks/bad.json NF-PL-005 被改" +
            " · INVALID   " +
            " · INVALID   ",
            "listing status text");

        var odd = ProtectionLockViewParser.Listing(Resp("{\"locks\":{},\"invalid\":\"nope\"}"));
        check(odd is not null && odd.Locks.Count == 0 && odd.Invalid.Count == 0, "listing non-array shapes empty");
        check(ProtectionLockViewParser.Listing(Resp("[]")) is null, "listing array result null");
        check(ProtectionLockViewParser.Listing(Resp("null")) is null, "listing null result null");
        check(ProtectionLockViewParser.Listing(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "listing missing result null");
    }

    private const string ShowJson = """
        {
          "schema":"nf-protection-lock-show/1",
          "lock":{
            "id":"pl_0000000000000003",
            "target":{"kind":"slot","path":"slot.json","selector":{"collection":"slots","id":"SLT-01"}},
            "digest":"d3","reason":"slot final",
            "locked_by":{"id":"human:alice","kind":"human","name":"Alice"},
            "locked_at":"2026-12-18T06:02:00+08:00","status":"released",
            "released_by":{"id":"human:bob","kind":"human","name":"Bob"},
            "released_at":"2026-12-18T06:03:00+08:00","release_reason":"done",
            "previous_lock_digests":["ld-old-1","ld-old-2"],"lock_digest":"ld3"
          },
          "stale":true,"current_digest":"cur3",
          "record_path":"protection-locks/pl_0000000000000003.json","show_digest":"sd"
        }
        """;

    private static void ShowViews(Action<bool, string> check)
    {
        var v = ProtectionLockViewParser.Show(Resp(ShowJson));
        check(v is not null, "show parsed");
        if (v is null) return;
        check(v.Record.Id == "pl_0000000000000003" && v.Record.Status == "released" && v.Record.Digest == "d3" && v.Record.Reason == "slot final", "show record fields");
        check(v.Record.Target.Kind == "slot" && v.Record.Target.SelectorCollection == "slots" && v.Record.Target.SelectorId == "SLT-01", "show target selector");
        check(v.Record.LockedAt == "2026-12-18T06:02:00+08:00" && v.Record.ReleasedAt == "2026-12-18T06:03:00+08:00" && v.Record.ReleaseReason == "done", "show timestamps/reason");
        check(v.Record.LockedBy.Name == "Alice" && v.Record.ReleasedBy.Name == "Bob", "show principals");
        check(v.Record.PreviousLockDigests == "[\"ld-old-1\",\"ld-old-2\"]" && v.Record.LockDigest == "ld3", "show digest chain raw");
        check(v.StaleText == "true" && v.CurrentDigest == "cur3", "show stale/current");
        Eq(check, ProtectionLockPageText.Show(v),
            "锁 pl_0000000000000003 status=released stale=true digest=d3 current=cur3 reason=slot final locked_by=Alice released_by=Bob release_reason=done previous_lock_digests=[\"ld-old-1\",\"ld-old-2\"]",
            "show text");

        var noLock = ProtectionLockViewParser.Show(Resp("{\"stale\":false,\"current_digest\":null}"));
        check(noLock is not null && noLock.Record.Id == "" && noLock.Record.LockedBy.Name == "" && noLock.StaleText == "false" && noLock.CurrentDigest == "", "show missing lock defaults");
        if (noLock is not null)
            Eq(check, ProtectionLockPageText.Show(noLock),
                "锁  status= stale=false digest= current= reason= locked_by= released_by= release_reason= previous_lock_digests=",
                "show empty text");
        check(ProtectionLockViewParser.Show(Resp("[]")) is null, "show array result null");
    }

    private const string CreateJson = """
        {"schema":"nf-protection-lock-operation/1","action":"create","ok":true,"already":false,"changed":true,"confirm":true,
         "lock_id":"pl_aaaaaaaaaaaaaaaa","lock_digest":"ldx","record_path":"protection-locks/pl_aaaaaaaaaaaaaaaa.json",
         "record":{"schema":"nf-protection-lock/1","id":"pl_aaaaaaaaaaaaaaaa","target":{"kind":"path","path":"docs/final.md"},
           "digest":"dx","reason":"final locked","locked_by":{"id":"human:alice","kind":"human","name":"Alice"},
           "locked_at":"2026-12-18T08:00:00+08:00","status":"active","released_by":null,"released_at":null,
           "release_reason":null,"previous_lock_digests":[],"lock_digest":"ldx"},
         "at":"2026-12-18T08:00:00+08:00","by":"human:alice","reason":"final locked","receipt_digest":"rd"}
        """;

    private const string ReleaseJson = """
        {"schema":"nf-protection-lock-operation/1","action":"release","ok":true,"already":true,"changed":false,"confirm":true,
         "lock_id":"pl_bbbbbbbbbbbbbbbb","lock_digest":"ld2","record_path":"protection-locks/pl_bbbbbbbbbbbbbbbb.json",
         "record":{"id":"pl_bbbbbbbbbbbbbbbb","status":"released",
           "released_by":{"id":"human:bob","kind":"human","name":"Bob"},
           "released_at":"2026-12-18T09:00:00+08:00","release_reason":"done",
           "previous_lock_digests":["ld-old"],"lock_digest":"ld2"},
         "at":"2026-12-18T09:00:00+08:00","by":"human:bob","reason":"done","receipt_digest":"rd2"}
        """;

    private static void OperationViews(Action<bool, string> check)
    {
        var c = ProtectionLockViewParser.Created(Resp(CreateJson));
        check(c is not null, "create parsed");
        if (c is not null)
        {
            check(c.LockId == "pl_aaaaaaaaaaaaaaaa" && c.Already == "false" && c.Changed == "true" && c.RecordPath == "protection-locks/pl_aaaaaaaaaaaaaaaa.json" && c.LockDigest == "ldx", "create fields");
            check(c.Record.Id == "pl_aaaaaaaaaaaaaaaa" && c.Record.Target.Kind == "path" && c.Record.Status == "active" && c.Record.LockedBy.Name == "Alice", "create record fields");
            check(c.Record.PreviousLockDigests == "[]" && c.Record.ReleaseReason == "", "create record empty chains");
            Eq(check, ProtectionLockPageText.CreateStatus(c),
                "create lock_id=pl_aaaaaaaaaaaaaaaa already=false changed=true record_path=protection-locks/pl_aaaaaaaaaaaaaaaa.json lock_digest=ldx",
                "create status text");
        }
        var replay = ProtectionLockViewParser.Created(Resp("{\"lock_id\":\"pl_x\",\"already\":true,\"changed\":false,\"record_path\":\"protection-locks/pl_x.json\",\"lock_digest\":\"ld\"}"));
        check(replay is not null && replay.Already == "true" && replay.Changed == "false" && replay.Record.Id == "", "create replay without record defaults empty");
        if (replay is not null)
            Eq(check, ProtectionLockPageText.CreateStatus(replay),
                "create lock_id=pl_x already=true changed=false record_path=protection-locks/pl_x.json lock_digest=ld",
                "create replay text");
        check(ProtectionLockViewParser.Created(Resp("\"nope\"")) is null, "create non-object result null");

        var r = ProtectionLockViewParser.Released(Resp(ReleaseJson));
        check(r is not null, "release parsed");
        if (r is not null)
        {
            check(r.LockId == "pl_bbbbbbbbbbbbbbbb" && r.Already == "true" && r.Changed == "false" && r.RecordPath == "protection-locks/pl_bbbbbbbbbbbbbbbb.json", "release fields");
            check(r.Record.ReleasedBy.Name == "Bob" && r.Record.ReleasedAt == "2026-12-18T09:00:00+08:00" && r.Record.ReleaseReason == "done", "release record fields");
            check(r.Record.PreviousLockDigests == "[\"ld-old\"]" && r.Record.LockDigest == "ld2", "release record chain raw");
            Eq(check, ProtectionLockPageText.ReleaseStatus(r),
                "release lock_id=pl_bbbbbbbbbbbbbbbb already=true changed=false released_by=Bob released_at=2026-12-18T09:00:00+08:00 release_reason=done previous_lock_digests=[\"ld-old\"] 记录保留:protection-locks/pl_bbbbbbbbbbbbbbbb.json",
                "release status text");
        }
        var noRec = ProtectionLockViewParser.Released(Resp("{\"lock_id\":\"pl_y\",\"already\":false,\"changed\":true,\"record_path\":\"protection-locks/pl_y.json\"}"));
        check(noRec is not null && noRec.Record.ReleasedBy.Name == "" && noRec.Record.PreviousLockDigests == "", "release missing record defaults empty");
        check(ProtectionLockViewParser.Released(Resp("5")) is null, "release number result null");
    }

    private const string CheckBlockedJson = """
        {"schema":"nf-protection-guard/1","decision":"blocked","allowed":false,"blocked":true,
         "changes_checked":1,"active_locks":2,
         "violations":[
           {"code":"NF-PL-030","lock_id":"pl_a","kind":"path","path":"docs/final.md","reason":"locked","fix":"先 release"},
           {"code":"NF-PL-021"}
         ],
         "warnings":[]}
        """;

    private static void CheckViews(Action<bool, string> check)
    {
        var v = ProtectionLockViewParser.Checked(Resp(CheckBlockedJson));
        check(v is not null, "check blocked parsed");
        if (v is null) return;
        check(v.Blocked && v.Decision == "blocked" && v.ChangesChecked == "1" && v.ActiveLocks == "2", "check blocked header");
        check(v.Violations.Count == 2, "check violation count");
        check(v.Violations[0].Code == "NF-PL-030" && v.Violations[0].LockId == "pl_a" && v.Violations[0].Reason == "locked" && v.Violations[0].Path == "docs/final.md" && v.Violations[0].Fix == "先 release", "check violation fields");
        check(v.Violations[1].Code == "NF-PL-021" && v.Violations[1].LockId == "" && v.Violations[1].Reason == "" && v.Violations[1].Path == "" && v.Violations[1].Fix == "", "check violation missing fields empty");
        Eq(check, ProtectionLockPageText.CheckStatus(v),
            "[BLOCKED NF-PL-030] 锁 pl_a · 原因:locked · 路径:docs/final.md · 修复:先 release\n" +
            "[BLOCKED NF-PL-021] 锁  · 原因: · 路径: · 修复:\n" +
            "blocked · decision=blocked · changes_checked=1 · active_locks=2",
            "check blocked text");

        var allow = ProtectionLockViewParser.Checked(Resp("{\"decision\":\"allow\",\"blocked\":false,\"changes_checked\":0,\"active_locks\":0,\"violations\":[]}"));
        check(allow is not null && !allow.Blocked && allow.Violations.Count == 0, "check allow parsed");
        if (allow is not null)
            Eq(check, ProtectionLockPageText.CheckStatus(allow),
                "allow · decision=allow · changes_checked=0 · active_locks=0",
                "check allow text");

        var stringTrue = ProtectionLockViewParser.Checked(Resp("{\"decision\":\"blocked\",\"blocked\":\"true\",\"changes_checked\":1,\"active_locks\":1}"));
        check(stringTrue is not null && !stringTrue.Blocked, "check blocked string true is not strict true");
        if (stringTrue is not null)
            Eq(check, ProtectionLockPageText.CheckStatus(stringTrue),
                "allow · decision=blocked · changes_checked=1 · active_locks=1",
                "check string true falls to allow prefix");

        foreach (var json in new[] { "1", "0", "null", "{}", "[]" })
        {
            var nonBool = ProtectionLockViewParser.Checked(Resp("{\"blocked\":" + json + "}"));
            check(nonBool is not null && !nonBool.Blocked, "check blocked only JSON true: " + json);
        }

        var junk = ProtectionLockViewParser.Checked(Resp("{\"blocked\":true,\"violations\":[null,\"junk\",7],\"decision\":\"blocked\"}"));
        check(junk is not null && junk.Violations.Count == 3, "check violations keep every array entry");
        if (junk is not null)
            Eq(check, ProtectionLockPageText.CheckStatus(junk),
                "[BLOCKED ] 锁  · 原因: · 路径: · 修复:\n" +
                "[BLOCKED ] 锁  · 原因: · 路径: · 修复:\n" +
                "[BLOCKED ] 锁  · 原因: · 路径: · 修复:\n" +
                "blocked · decision=blocked · changes_checked= · active_locks=",
                "check junk violation text");

        var nonArray = ProtectionLockViewParser.Checked(Resp("{\"blocked\":false,\"violations\":{},\"decision\":\"allow\"}"));
        check(nonArray is not null && nonArray.Violations.Count == 0, "check non-array violations empty");
        check(ProtectionLockViewParser.Checked(Resp("[]")) is null, "check array result null");
    }

    private static void PayloadBoundaries(Action<bool, string> check)
    {
        var path = ProtectionLockPayloads.Target("path", "docs/final.md", "/ignored", "1", "2", "slots", "SLT-01");
        Eq(check, path.Value.ToJsonString(), "{\"kind\":\"path\",\"path\":\"docs/final.md\"}", "target path payload");

        var field = ProtectionLockPayloads.Target("field", "fields.json", " /b/c ", "", "", "", "");
        Eq(check, field.Value.ToJsonString(), "{\"kind\":\"field\",\"path\":\"fields.json\",\"pointer\":\"/b/c\"}", "target field pointer trimmed");

        var fieldBlank = ProtectionLockPayloads.Target("field", "fields.json", "   ", "", "", "", "");
        Eq(check, fieldBlank.Value.ToJsonString(), "{\"kind\":\"field\",\"path\":\"fields.json\"}", "target field blank pointer omitted");

        var block = ProtectionLockPayloads.Target("block", "lines.txt", "", " 2 ", "3", "", "");
        Eq(check, block.Value.ToJsonString(), "{\"kind\":\"block\",\"path\":\"lines.txt\",\"line_start\":2,\"line_end\":3}", "target block line ints");

        var blockOdd = ProtectionLockPayloads.Target("block", "lines.txt", "", "x", "2.5", "", "");
        Eq(check, blockOdd.Value.ToJsonString(), "{\"kind\":\"block\",\"path\":\"lines.txt\"}", "target block non-int lines omitted");

        var slot = ProtectionLockPayloads.Target("slot", "slot.json", "", "", "", " slots ", " SLT-01 ");
        Eq(check, slot.Value.ToJsonString(), "{\"kind\":\"slot\",\"path\":\"slot.json\",\"selector\":{\"collection\":\"slots\",\"id\":\"SLT-01\"}}", "target slot selector trimmed");

        var slotBlank = ProtectionLockPayloads.Target("slot", "slot.json", "", "", "", " ", "");
        Eq(check, slotBlank.Value.ToJsonString(), "{\"kind\":\"slot\",\"path\":\"slot.json\",\"selector\":{}}", "target slot empty selector still present");

        JsonObject convertedTarget = slot;
        Eq(check, convertedTarget.ToJsonString(), "{\"kind\":\"slot\",\"path\":\"slot.json\",\"selector\":{\"collection\":\"slots\",\"id\":\"SLT-01\"}}", "target implicit conversion");
        check(!ReferenceEquals(convertedTarget, slot.Value), "target payload builds fresh value");

        var changes = ProtectionLockPayloads.Changes("docs/final.md", "before\n中文", "after");
        var value = changes.Value;
        check(value.Count == 1, "changes single entry");
        var change = value[0] as JsonObject;
        check(change is not null && change["path"]?.GetValue<string>() == "docs/final.md", "changes path");
        check(change is not null && change["before"]?.GetValue<string>() == "before\n中文" && change["after"]?.GetValue<string>() == "after", "changes before/after raw");
        check(change is not null && change.Count == 3, "changes only path/before/after keys");
        check(change is not null && change["path"]?.GetValue<string>() == "docs/final.md" && change["before"] is not null && change["after"] is not null, "changes keys present");
        JsonArray convertedChanges = changes;
        check(convertedChanges.Count == 1 && convertedChanges[0] is JsonObject, "changes implicit conversion");
        check(!ReferenceEquals(convertedChanges, changes.Value), "changes payload builds fresh value");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new ProtectionLockPageViewModel();
        check(vm.LockIds.Count == 0 && vm.IdAt(0) is null, "vm initially empty");
        var list = ProtectionLockViewParser.Listing(Resp(ListingJson));
        check(list is not null, "listing parsed for vm");
        if (list is null) return;
        vm.AcceptList(list);
        check(vm.LockIds.Count == 4, "vm keeps one id per object lock row");
        check(vm.LockIds[0] == "pl_0000000000000001" && vm.LockIds[1] == "pl_0000000000000002" && vm.LockIds[2] == "pl_0000000000000003" && vm.LockIds[3] == "pl_0000000000000004", "vm ids aligned with list rows");
        check(vm.IdAt(-1) is null && vm.IdAt(4) is null && vm.IdAt(2) == "pl_0000000000000003", "vm id selection bounds");
        vm.Clear();
        check(vm.LockIds.Count == 0 && vm.IdAt(0) is null, "vm clear resets ids");
        var threw = false;
        try { vm.AcceptList(null!); } catch (ArgumentNullException) { threw = true; }
        check(threw, "vm rejects null listing");
    }
}
