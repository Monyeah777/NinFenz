using System.Text.Json;
using NFStudio.App.Core.Domain.AiLedger;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：AiLedgerPage typed view / parser / 文案 / view model 边界单测（不依赖 core/UI）。</summary>
internal static class AiLedgerViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            HistoryAndText(check);
            AppendAndText(check);
            TraceAndText(check);
            VerifyAndText(check);
            ExportAndText(check);
            Helpers(check);
            EdgeCases(check);
            ViewModelShape(check);
        }
        catch (Exception ex)
        {
            check(false, "AiLedgerViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static JsonElement El(string json) => JsonDocument.Parse(json).RootElement.Clone();

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string HistoryJson = """
        {
          "schema": "nf-ai-history/1",
          "count": 2,
          "total": 5,
          "ledger_digest": "ld-h",
          "head_digest": "hd-h",
          "list_digest": "list-h",
          "selection": {"kind": "document", "id": "drafts/a.md", "path": null, "action_id": null},
          "records": [
            {
              "ledger_seq": 1,
              "id": "aip_1",
              "at": "2026-12-18T02:01:00+08:00",
              "subject": {"kind": "document", "id": "drafts/a.md", "path": "drafts/a.md", "digest_before": "b1", "digest_after": "a1"},
              "provider": {"id": "acme", "kind": "declared", "card_id": null, "card_digest": null},
              "model": "model-a",
              "prompt_version": "pv1",
              "context_manifest_id": null,
              "context_digest": "cd1",
              "usage": {"prompt_tokens": null, "completion_tokens": null, "total_tokens": null, "cost": null, "unit": "not_recorded", "source": "not_recorded"},
              "output_digest": "od1",
              "task_id": null,
              "task_digest": null,
              "candidate_id": "cd_1",
              "action_ids": [],
              "acceptance": {"accepted_by": "probe", "accepted_at": "2026-12-18T02:01:00+08:00", "acceptance_digest": "ad1"},
              "source": {"kind": "candidate", "id": "cd_1", "path": "candidates/x.json"},
              "record_digest": "rd1"
            },
            {
              "ledger_seq": 2,
              "id": "aip_2",
              "at": "later",
              "subject": {"kind": "slot", "id": "st_1"},
              "provider": {"id": "acme", "kind": "local"},
              "model": "model-b",
              "action_ids": ["aa_1", "aa_2"],
              "acceptance": null,
              "record_digest": "rd2"
            },
            "junk", null, 3
          ]
        }
        """;

    private static void HistoryAndText(Action<bool, string> check)
    {
        var h = AiLedgerParser.History(Resp(HistoryJson));
        Eq(check, h.Count, "2", "history count text");
        Eq(check, h.Total, "5", "history total text");
        Eq(check, h.LedgerDigest, "ld-h", "history ledger_digest");
        Eq(check, h.HeadDigest, "hd-h", "history head_digest");
        Eq(check, h.ListDigest, "list-h", "history list_digest");
        Eq(check, h.Selection, "{\"kind\":\"document\",\"id\":\"drafts/a.md\",\"path\":null,\"action_id\":null}", "history selection compact JSON");
        check(h.Records.Count == 2, "history records skip non-object entries");
        if (h.Records.Count != 2) return;
        var r = h.Records[0];
        Eq(check, r.LedgerSeq, "1", "record ledger_seq");
        Eq(check, r.Id, "aip_1", "record id");
        Eq(check, r.Subject.Kind + ":" + r.Subject.Id + "@" + r.Subject.Path, "document:drafts/a.md@drafts/a.md", "record subject");
        Eq(check, r.Subject.DigestBefore + "->" + r.Subject.DigestAfter, "b1->a1", "record subject digests");
        Eq(check, r.Provider.Id + "(" + r.Provider.Kind + ")card=" + r.Provider.CardId + "/" + r.Provider.CardDigest, "acme(declared)card=/", "record provider ref");
        Eq(check, r.Usage.PromptTokens + "/" + r.Usage.CompletionTokens + "/" + r.Usage.TotalTokens, "//", "record usage null tokens become empty");
        Eq(check, r.Usage.Unit + "|" + r.Usage.Source, "not_recorded|not_recorded", "record usage unit/source");
        Eq(check, r.Acceptance.AcceptedBy + "|" + r.Acceptance.AcceptedAt + "|" + r.Acceptance.AcceptanceDigest,
            "probe|2026-12-18T02:01:00+08:00|ad1", "record acceptance");
        Eq(check, r.Source.Kind + ":" + r.Source.Id + "@" + r.Source.Path, "candidate:cd_1@candidates/x.json", "record source");
        Eq(check, r.RecordDigest, "rd1", "record record_digest");
        Eq(check, r.ActionIds, "[]", "empty action_ids array text");
        Eq(check, r.ContextManifestId + "|" + r.ContextDigest, "|cd1", "record context null manifest id");

        Eq(check, AiLedgerText.RecordLine(r),
            "#1 aip_1 · at=2026-12-18T02:01:00+08:00 · subject=document:drafts/a.md (drafts/a.md) · before=b1 → after=a1 · provider=acme(declared) card=/ · model=model-a · prompt_version=pv1 · context_manifest_id= context_digest=cd1 · tokens=// cost= not_recorded src=not_recorded · output_digest=od1 · task_id= task_digest= · candidate_id=cd_1 action_ids=[] · accepted_by=probe accepted_at=2026-12-18T02:01:00+08:00 acceptance_digest=ad1 · source=candidate:cd_1 candidates/x.json · record_digest=rd1",
            "RecordLine full old copy");
        Eq(check, AiLedgerText.HistoryRow(r),
            "#1 · aip_1 · 2026-12-18T02:01:00+08:00 · document:drafts/a.md · acme/model-a · accepted_by=probe · rd1",
            "HistoryRow full old copy");
        Eq(check, AiLedgerText.History(h),
            "史料 2/5 条 · ledger_digest=ld-h · head_digest=hd-h · list_digest=list-h · filters={\"kind\":\"document\",\"id\":\"drafts/a.md\",\"path\":null,\"action_id\":null}",
            "History summary full old copy");

        var r2 = h.Records[1];
        Eq(check, r2.ActionIds, "[aa_1,aa_2]", "action_ids array joined with S semantics");
        Eq(check, r2.Subject.Path + "|" + r2.Subject.DigestBefore + "|" + r2.Subject.DigestAfter, "||", "missing subject fields empty");
        Eq(check, r2.Acceptance.AcceptedBy, "", "null acceptance becomes empty view");
        Eq(check, AiLedgerText.HistoryRow(r2),
            "#2 · aip_2 · later · slot:st_1 · acme/model-b · accepted_by= · rd2",
            "sparse history row keeps every label");
    }

    private const string AppendJson = """
        {
          "added": true, "already": false,
          "record_id": "aip_9", "seq": 3, "count": 3,
          "ledger_digest": "ld-a", "head_digest": "hd-a", "append_digest": "ad-a",
          "record": {
            "ledger_seq": 3, "id": "aip_9", "at": "now",
            "subject": {"kind": "document", "id": "d.md", "path": "d.md", "digest_before": "b", "digest_after": "a"},
            "provider": {"id": "acme", "kind": "declared", "card_id": "card", "card_digest": "cd"},
            "model": "m", "prompt_version": "pv", "context_manifest_id": "ctx", "context_digest": "cdig",
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30, "cost": 1.5, "unit": "usd", "source": "reported"},
            "output_digest": "od", "task_id": "t1", "task_digest": "tdig", "candidate_id": "c1",
            "action_ids": ["aa_1", "aa_2"],
            "acceptance": {"accepted_by": "me", "accepted_at": "at1", "acceptance_digest": "adg"},
            "source": {"kind": "action", "id": "aa_1", "path": "journal.json"},
            "record_digest": "rd9"
          }
        }
        """;

    private static void AppendAndText(Action<bool, string> check)
    {
        var a = AiLedgerParser.Append(Resp(AppendJson));
        check(a.AddedTruth && !a.AlreadyTruth, "append truth reads added/ already");
        Eq(check, a.RecordId + "|" + a.Seq + "|" + a.Count, "aip_9|3|3", "append receipt ids");
        Eq(check, a.Record.Usage.Cost + "|" + a.Record.Usage.Unit, "1.5|usd", "record usage numeric/text");
        Eq(check, a.Record.ActionIds, "[aa_1,aa_2]", "append record action_ids");
        Eq(check, AiLedgerText.Append(a),
            "已追加史料记录：record_id=aip_9 · seq=3 · count=3 · ledger_digest=ld-a · head_digest=hd-a · append_digest=ad-a\n#3 aip_9 · at=now · subject=document:d.md (d.md) · before=b → after=a · provider=acme(declared) card=card/cd · model=m · prompt_version=pv · context_manifest_id=ctx context_digest=cdig · tokens=10/20/30 cost=1.5 usd src=reported · output_digest=od · task_id=t1 task_digest=tdig · candidate_id=c1 action_ids=[aa_1,aa_2] · accepted_by=me accepted_at=at1 acceptance_digest=adg · source=action:aa_1 journal.json · record_digest=rd9",
            "Append text full old copy");

        var already = AiLedgerParser.Append(Resp("{\"added\":false,\"already\":true,\"record_id\":\"r\"}"));
        check(!already.AddedTruth && already.AlreadyTruth, "already=true truth");
        Eq(check, AiLedgerText.Append(already),
            "同来源同内容已有史料（幂等 already=true）：record_id=r · seq= · count= · ledger_digest= · head_digest= · append_digest=\n" + AiLedgerText.RecordLine(new AiLedgerRecordView()),
            "already head text + empty record line");

        var addedString = AiLedgerParser.Append(Resp("{\"added\":\"TRUE\",\"record_id\":\"r\"}"));
        check(addedString.AddedTruth, "string TRUE is truthy like PageUi.Truth");
        Eq(check, AiLedgerText.Append(addedString).Split('：')[0], "已追加史料记录", "added head text");

        var notTruthy = AiLedgerParser.Append(Resp("{\"added\":\"yes\",\"already\":1,\"record_id\":\"r\"}"));
        check(!notTruthy.AddedTruth && !notTruthy.AlreadyTruth, "non-true strings/numbers are not truthy");
        Eq(check, AiLedgerText.Append(notTruthy),
            "史料回执：record_id=r · seq= · count= · ledger_digest= · head_digest= · append_digest=\n" + AiLedgerText.RecordLine(new AiLedgerRecordView()),
            "receipt fallback head text");
        Eq(check, AiLedgerText.RecordLine(null), AiLedgerText.RecordLine(new AiLedgerRecordView()), "RecordLine null = empty record");
    }

    private const string TraceJson = """
        {
          "schema": "nf-ai-trace/1",
          "count": 1, "ledger_digest": "ld-t", "head_digest": "hd-t", "trace_digest": "td-t",
          "items": [
            {
              "record_id": "aip_1", "trace_digest": "item-td",
              "ledger": {"seq": 1, "verified": true, "entry_digest": "ed-1"},
              "subject_live": {"exists": true, "path": "drafts/a.md", "digest": "dg", "matches_digest_after": true},
              "task": {"status": "verified", "task_id": "st_1", "task_digest": "tdig", "actual_digest": "adig", "path": "slot-tasks/st_1.json"},
              "context": {"status": "verified", "context_manifest_id": "ctx_1", "call_id": "call_1", "context_digest": "cdig", "digest_matches": true, "manifest_path": "context-manifests/call_1.json", "manifest_digest": "mdig", "proof": "proof text"},
              "provider": {"status": "verified", "provider_id": "prov_1", "kind": "local", "card_id": "card_1", "card_digest": "cdig2", "actual_digest": "adig2", "path": "provider-cards/card_1.json"},
              "candidate": null,
              "action": {"status": "applied", "id": "aa_1"},
              "acceptance": [1, "x"],
              "record": {
                "ledger_seq": 1, "id": "aip_1", "at": "t1",
                "subject": {"kind": "document", "id": "drafts/a.md", "path": "drafts/a.md", "digest_before": "b1", "digest_after": "a1"},
                "provider": {"id": "acme", "kind": "declared", "card_id": null, "card_digest": null},
                "model": "m", "prompt_version": "pv", "context_manifest_id": "ctx_1", "context_digest": "cdig",
                "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3, "cost": null, "unit": "usd", "source": "reported"},
                "output_digest": "od", "task_id": "st_1", "task_digest": "tdig", "candidate_id": null,
                "action_ids": ["aa_1"],
                "acceptance": {"accepted_by": "me", "accepted_at": "t2", "acceptance_digest": "adg"},
                "source": {"kind": "action", "id": "aa_1", "path": "journal.json"},
                "record_digest": "rd"
              }
            },
            {"record_id": "aip_2", "trace_digest": "item-td2", "candidate": "text", "record": "not-object"},
            "junk", 5, null
          ]
        }
        """;

    private static void TraceAndText(Action<bool, string> check)
    {
        var t = AiLedgerParser.Trace(Resp(TraceJson));
        Eq(check, t.Count + "|" + t.LedgerDigest + "|" + t.HeadDigest + "|" + t.TraceDigest, "1|ld-t|hd-t|td-t", "trace header fields");
        check(t.Items.Count == 2, "trace items skip non-object entries");
        if (t.Items.Count != 2) return;
        var it = t.Items[0];
        Eq(check, it.RecordId + "|" + it.TraceDigest, "aip_1|item-td", "trace item ids");
        Eq(check, it.Ledger.Seq + "|" + it.Ledger.Verified + "|" + it.Ledger.EntryDigest, "1|true|ed-1", "trace ledger link");
        Eq(check, it.SubjectLive.Exists + "|" + it.SubjectLive.Path + "|" + it.SubjectLive.Digest + "|" + it.SubjectLive.MatchesDigestAfter,
            "true|drafts/a.md|dg|true", "trace subject_live");
        Eq(check, it.Task.Status + "|" + it.Task.TaskId + "|" + it.Task.TaskDigest + "|" + it.Task.ActualDigest + "|" + it.Task.Path,
            "verified|st_1|tdig|adig|slot-tasks/st_1.json", "trace task");
        Eq(check, it.Context.Status + "|" + it.Context.ContextManifestId + "|" + it.Context.CallId + "|" + it.Context.ContextDigest + "|" + it.Context.DigestMatches + "|" + it.Context.ManifestPath + "|" + it.Context.ManifestDigest + "|" + it.Context.Proof,
            "verified|ctx_1|call_1|cdig|true|context-manifests/call_1.json|mdig|proof text", "trace context");
        Eq(check, it.Provider.Status + "|" + it.Provider.ProviderId + "|" + it.Provider.Kind + "|" + it.Provider.CardId + "|" + it.Provider.CardDigest + "|" + it.Provider.ActualDigest + "|" + it.Provider.Path,
            "verified|prov_1|local|card_1|cdig2|adig2|provider-cards/card_1.json", "trace provider card");
        Eq(check, it.CandidateRaw + "|" + it.ActionRaw + "|" + it.AcceptanceRaw,
            "-|{\"status\":\"applied\",\"id\":\"aa_1\"}|[1,\"x\"]", "trace raw candidate/action/acceptance");
        check(it.Record is not null && it.Record.Id == "aip_1" && it.Record.Usage.PromptTokens == "1", "trace record parsed");

        var expected = string.Join("\n", new[] {
            "追源 1 条 · ledger_digest=ld-t · head_digest=hd-t · trace_digest=td-t",
            "记录 aip_1 · ledger seq=1 verified=true entry_digest=ed-1 · trace_digest=item-td",
            "  subject_live: exists=true path=drafts/a.md digest=dg matches_recorded_after=true",
            "  task: status=verified task_id=st_1 task_digest=tdig actual=adig path=slot-tasks/st_1.json",
            "  context: status=verified manifest_id=ctx_1 call_id=call_1 context_digest=cdig digest_matches=true manifest_path=context-manifests/call_1.json manifest_digest=mdig · proof=proof text",
            "  provider: status=verified provider_id=prov_1 kind=local card_id=card_1 card_digest=cdig2 actual=adig2 path=provider-cards/card_1.json",
            "  candidate: -",
            "  action: {\"status\":\"applied\",\"id\":\"aa_1\"}",
            "  acceptance: [1,\"x\"]",
            "  record: #1 aip_1 · at=t1 · subject=document:drafts/a.md (drafts/a.md) · before=b1 → after=a1 · provider=acme(declared) card=/ · model=m · prompt_version=pv · context_manifest_id=ctx_1 context_digest=cdig · tokens=1/2/3 cost= usd src=reported · output_digest=od · task_id=st_1 task_digest=tdig · candidate_id= action_ids=[aa_1] · accepted_by=me accepted_at=t2 acceptance_digest=adg · source=action:aa_1 journal.json · record_digest=rd",
            "记录 aip_2 · ledger seq= verified= entry_digest= · trace_digest=item-td2",
            "  subject_live: exists= path= digest= matches_recorded_after=",
            "  task: status= task_id= task_digest= actual= path=",
            "  context: status= manifest_id= call_id= context_digest= digest_matches= manifest_path= manifest_digest= · proof=",
            "  provider: status= provider_id= kind= card_id= card_digest= actual= path=",
            "  candidate: \"text\"",
            "  action: -",
            "  acceptance: -",
        });
        Eq(check, AiLedgerText.Trace(t), expected, "Trace text full old copy + missing record omitted");
        check(t.Items[1].Record is null, "trace record non-object -> no record line");
        Eq(check, t.Items[1].CandidateRaw, "\"text\"", "trace candidate string keeps JSON quotes");
    }

    private const string VerifyJson = """
        {"ok": true, "count": 3, "ledger_digest": "ld-v", "recomputed_ledger_digest": "rld-v",
         "head_digest": "hd-v", "recomputed_head_digest": "rhd-v", "verify_digest": "vd-v", "issues": []}
        """;

    private static void VerifyAndText(Action<bool, string> check)
    {
        var v = AiLedgerParser.Verify(Resp(VerifyJson));
        Eq(check, v.Ok, "true", "verify ok text");
        Eq(check, v.Count, "3", "verify count text");
        Eq(check, v.LedgerDigest + "|" + v.RecomputedLedgerDigest + "|" + v.HeadDigest + "|" + v.RecomputedHeadDigest + "|" + v.VerifyDigest,
            "ld-v|rld-v|hd-v|rhd-v|vd-v", "verify digests");
        check(v.Issues.Count == 0, "verify ok has no issues");
        Eq(check, AiLedgerText.Verify(v),
            "账本复核 ok=true · count=3 · ledger_digest=ld-v · recomputed_ledger_digest=rld-v · head_digest=hd-v · recomputed_head_digest=rhd-v · verify_digest=vd-v",
            "Verify text ok full old copy");

        var bad = AiLedgerParser.Verify(Resp("{\"ok\":false,\"count\":1,\"ledger_digest\":\"ld\",\"recomputed_ledger_digest\":null,\"head_digest\":null,\"recomputed_head_digest\":\"rhd\",\"verify_digest\":\"vd\",\"issues\":[{\"code\":\"NF-AIL-009\",\"path\":\"$.entries[0]\",\"message\":\"tampered\",\"fix\":\"restore\"},{\"code\":\"NF-AIL-010\"},\"junk\",null]}"));
        Eq(check, bad.Ok, "false", "verify tampered ok text false");
        check(bad.Issues.Count == 2, "verify issues skip non-object entries");
        Eq(check, AiLedgerText.Verify(bad),
            "账本复核 ok=false · count=1 · ledger_digest=ld · recomputed_ledger_digest= · head_digest= · recomputed_head_digest=rhd · verify_digest=vd\n[ISSUE] NF-AIL-009 @ $.entries[0]: tampered · fix: restore\n[ISSUE] NF-AIL-010 @ :  · fix: ",
            "Verify text tampered issues full old copy");
        Eq(check, AiLedgerText.IssueLine(bad.Issues[0]), "[ISSUE] NF-AIL-009 @ $.entries[0]: tampered · fix: restore", "IssueLine old copy");
    }

    private const string ExportJson = """
        {"count": 2, "format": "json", "file": "exports/fx.json", "manifest_file": "exports/fx.json.manifest.json",
         "file_sha256": "sha", "export_digest": "ed", "manifest_digest": "md", "ledger_digest": "ld", "head_digest": "hd",
         "filters": {"kind": "document", "path": null}, "record_digests": ["rd1", "rd2"]}
        """;

    private static void ExportAndText(Action<bool, string> check)
    {
        var e = AiLedgerParser.Export(Resp(ExportJson));
        Eq(check, e.Count + "|" + e.Format + "|" + e.File, "2|json|exports/fx.json", "export count/format/file");
        Eq(check, e.ManifestFile, "exports/fx.json.manifest.json", "export manifest_file");
        Eq(check, e.FileSha256 + "|" + e.ExportDigest + "|" + e.ManifestDigest + "|" + e.LedgerDigest + "|" + e.HeadDigest,
            "sha|ed|md|ld|hd", "export digests");
        Eq(check, e.Filters, "{\"kind\":\"document\",\"path\":null}", "export filters compact JSON");
        Eq(check, e.RecordDigests, "[\"rd1\",\"rd2\"]", "export record_digests compact JSON");
        Eq(check, AiLedgerText.Export(e),
            "已导出史料 2 条 · format=json · file=exports/fx.json · manifest=exports/fx.json.manifest.json · file_sha256=sha · export_digest=ed · manifest_digest=md · ledger_digest=ld · head_digest=hd · filters={\"kind\":\"document\",\"path\":null} · record_digests=[\"rd1\",\"rd2\"]",
            "Export text full old copy");

        var bare = AiLedgerParser.Export(Resp("{\"count\":0}"));
        Eq(check, bare.Filters + "|" + bare.RecordDigests, "{}|[]", "export missing filters/record_digests fallback");
        var nulls = AiLedgerParser.Export(Resp("{\"filters\":null,\"record_digests\":null}"));
        Eq(check, nulls.Filters + "|" + nulls.RecordDigests, "{}|[]", "export JSON null filters/record_digests fallback");
    }

    private static void Helpers(Action<bool, string> check)
    {
        check(AiLedgerJson.Root(Resp("{\"a\":1}")) is not null, "Root accepts result object");
        check(AiLedgerJson.Root(Resp("[1,2]")) is null, "Root rejects array result");
        check(AiLedgerJson.Root(Resp("\"text\"")) is null, "Root rejects string result");
        check(AiLedgerJson.Root(Resp("42")) is null, "Root rejects number result");
        check(AiLedgerJson.Root(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "Root missing result is null");

        Eq(check, AiLedgerJson.NodeText(El("42")), "42", "NodeText number raw");
        Eq(check, AiLedgerJson.NodeText(El("true")), "true", "NodeText bool raw");
        Eq(check, AiLedgerJson.NodeText(El("\"x\"")), "x", "NodeText string raw");
        Eq(check, AiLedgerJson.NodeText(El("[1,2]")), "[1,2]", "NodeText array compact");
        Eq(check, AiLedgerJson.NodeText(El("{\"a\":1}")), "{\"a\":1}", "NodeText object compact");
        Eq(check, AiLedgerJson.NodeText(El("null")), "", "NodeText JSON null empty");
        Eq(check, AiLedgerJson.NodeText(null), "", "NodeText missing node empty");

        var parent = El("{\"a\":null,\"b\":[1,2],\"c\":\"x\",\"o\":{\"k\":1},\"t\":true,\"n\":3,\"arr\":[\"a\",\"b\"]}");
        Eq(check, AiLedgerJson.Read(parent, "c"), "x", "Read string raw");
        Eq(check, AiLedgerJson.Read(parent, "b"), "[1,2]", "Read non-string compact");
        Eq(check, AiLedgerJson.Read(parent, "a"), "", "Read JSON null empty");
        Eq(check, AiLedgerJson.Read(parent, "missing"), "", "Read missing empty");
        Eq(check, AiLedgerJson.Read(parent, "t"), "true", "Read bool raw");
        Eq(check, AiLedgerJson.Read(parent, "n"), "3", "Read number raw");
        check(AiLedgerJson.Object(parent, "o") is not null && AiLedgerJson.Object(parent, "c") is null, "Object only object nodes");
        check(AiLedgerJson.Object(parent, "missing") is null, "Object missing null");
        check(AiLedgerJson.Object(parent, "b") is null, "Object array is null");

        check(AiLedgerJson.Truth(El("true")), "Truth bool true");
        check(AiLedgerJson.Truth(El("\"true\"")), "Truth string true");
        check(AiLedgerJson.Truth(El("\"TRUE\"")), "Truth string TRUE case-insensitive");
        check(AiLedgerJson.Truth(El("\"True\"")), "Truth string True case-insensitive");
        check(!AiLedgerJson.Truth(El("false")), "Truth bool false");
        check(!AiLedgerJson.Truth(El("\"false\"")), "Truth string false");
        check(!AiLedgerJson.Truth(El("\"yes\"")), "Truth string yes false");
        check(!AiLedgerJson.Truth(El("1")), "Truth number 1 false");
        check(!AiLedgerJson.Truth(El("1")), "Truth number 1 false again");
        check(!AiLedgerJson.Truth(El("null")), "Truth JSON null false");
        check(!AiLedgerJson.Truth(null), "Truth missing node false");
        check(AiLedgerJson.Truth(parent, "t") && !AiLedgerJson.Truth(parent, "n") && !AiLedgerJson.Truth(parent, "missing"), "Truth by property");
        check(!AiLedgerJson.Truth(parent, "c"), "Truth string x false");

        Eq(check, AiLedgerJson.CompactOr(parent, "c", "fb"), "\"x\"", "CompactOr string keeps JSON quotes");
        Eq(check, AiLedgerJson.CompactOr(parent, "o", "fb"), "{\"k\":1}", "CompactOr object compact");
        Eq(check, AiLedgerJson.CompactOr(parent, "a", "fb"), "fb", "CompactOr JSON null fallback");
        Eq(check, AiLedgerJson.CompactOr(parent, "missing", "fb"), "fb", "CompactOr missing fallback");
        Eq(check, AiLedgerJson.CompactOr(parent, "t", "fb"), "true", "CompactOr bool");
        Eq(check, AiLedgerJson.CompactOr(parent, "n", "fb"), "3", "CompactOr number");
        Eq(check, AiLedgerJson.CompactOr(null, "c", "fb"), "fb", "CompactOr null parent fallback");

        Eq(check, AiLedgerJson.ArrayText(parent, "arr"), "[a,b]", "ArrayText strings use S raw text");
        Eq(check, AiLedgerJson.ArrayText(parent, "b"), "[1,2]", "ArrayText numbers use S raw text");
        Eq(check, AiLedgerJson.ArrayText(parent, "c"), "[]", "ArrayText non-array -> []");
        Eq(check, AiLedgerJson.ArrayText(parent, "missing"), "[]", "ArrayText missing -> []");
        var mixed = El("{\"m\":[1,true,null,{\"k\":1},\"x\"]}");
        Eq(check, AiLedgerJson.ArrayText(mixed, "m"), "[1,true,,{\"k\":1},x]", "ArrayText null element empty, object compact, string raw");

        var items = El("{\"items\":[{\"x\":1},\"j\",null,[1],{\"y\":2}],\"nums\":[1,2,3]}");
        check(AiLedgerJson.ObjectItems(items, "items").Count == 2, "ObjectItems skips non-object entries");
        check(AiLedgerJson.ObjectItems(items, "nums").Count == 0, "ObjectItems on scalar array empty");
        check(AiLedgerJson.ObjectItems(items, "missing").Count == 0, "ObjectItems missing empty");
        check(AiLedgerJson.ObjectItems(items, "items")[1].GetProperty("y").GetInt32() == 2, "ObjectItems keeps object values");
    }

    private static void EdgeCases(Action<bool, string> check)
    {
        foreach (var json in new[] { "[1,2]", "\"text\"", "null", "42" })
        {
            var h = AiLedgerParser.History(Resp(json));
            check(h.Count == "" && h.Total == "" && h.LedgerDigest == "" && h.HeadDigest == "" && h.ListDigest == ""
                && h.Selection == "{}" && h.Records.Count == 0, "non-object history -> default view: " + json);
            var a = AiLedgerParser.Append(Resp(json));
            check(!a.AddedTruth && !a.AlreadyTruth && a.RecordId == "" && a.Seq == "" && a.Count == ""
                && a.LedgerDigest == "" && a.HeadDigest == "" && a.AppendDigest == "" && a.Record.Id == "",
                "non-object append -> default view: " + json);
            var t = AiLedgerParser.Trace(Resp(json));
            check(t.Count == "" && t.LedgerDigest == "" && t.HeadDigest == "" && t.TraceDigest == "" && t.Items.Count == 0,
                "non-object trace -> default view: " + json);
            var v = AiLedgerParser.Verify(Resp(json));
            check(v.Ok == "" && v.Count == "" && v.VerifyDigest == "" && v.Issues.Count == 0, "non-object verify -> default view: " + json);
            var e = AiLedgerParser.Export(Resp(json));
            check(e.Count == "" && e.Format == "" && e.File == "" && e.FileSha256 == "" && e.Filters == "{}" && e.RecordDigests == "[]",
                "non-object export -> default view: " + json);
        }
        var noResult = CoreResponse.Parse("{\"ok\":false,\"exit\":1}");
        check(AiLedgerParser.History(noResult).Records.Count == 0 && AiLedgerParser.Append(noResult).RecordId == ""
            && AiLedgerParser.Trace(noResult).Items.Count == 0 && AiLedgerParser.Verify(noResult).Issues.Count == 0
            && AiLedgerParser.Export(noResult).Filters == "{}", "missing result -> default views");

        var nonArray = AiLedgerParser.History(Resp("{\"count\":1,\"records\":\"none\",\"selection\":null}"));
        check(nonArray.Count == "1" && nonArray.Records.Count == 0 && nonArray.Selection == "{}", "non-array records -> empty list, null selection fallback");
        var selectionString = AiLedgerParser.History(Resp("{\"selection\":\"x\"}"));
        Eq(check, selectionString.Selection, "\"x\"", "selection non-object uses compact JSON text");
        var traceItemsString = AiLedgerParser.Trace(Resp("{\"count\":2,\"items\":\"none\"}"));
        check(traceItemsString.Count == "2" && traceItemsString.Items.Count == 0, "non-array trace items -> empty list");
        var verifyIssuesString = AiLedgerParser.Verify(Resp("{\"ok\":\"false\",\"issues\":\"none\"}"));
        check(verifyIssuesString.Ok == "false" && verifyIssuesString.Issues.Count == 0, "non-array verify issues -> empty list");
        var appendRecordString = AiLedgerParser.Append(Resp("{\"record\":\"not-object\"}"));
        Eq(check, appendRecordString.Record.Id, "", "append non-object record -> empty record view");
        Eq(check, appendRecordString.Record.ActionIds, "[]", "append empty record action_ids default");
        var traceRecordString = AiLedgerParser.Trace(Resp("{\"items\":[{\"record\":\"not-object\"}]}"));
        check(traceRecordString.Items.Count == 1 && traceRecordString.Items[0].Record is null, "trace non-object record -> null record");
    }

    private static void ViewModelShape(Action<bool, string> check)
    {
        var vm = new AiLedgerPageViewModel(new AiLedgerService(null!, "root-ai-ledger-x"));
        Eq(check, vm.Root, "root-ai-ledger-x", "view model Root forwards service");
        check(typeof(AiLedgerCall<AiLedgerAppendView>).IsGenericType, "typed call wrapper append exists");
        check(typeof(AiLedgerCall<AiLedgerHistoryView>).IsGenericType, "typed call wrapper history exists");
        check(typeof(AiLedgerCall<AiLedgerTraceView>).IsGenericType, "typed call wrapper trace exists");
        check(typeof(AiLedgerCall<AiLedgerVerifyView>).IsGenericType, "typed call wrapper verify exists");
        check(typeof(AiLedgerCall<AiLedgerExportView>).IsGenericType, "typed call wrapper export exists");
        var t = typeof(AiLedgerPageViewModel);
        check(t.GetMethod("Append") is not null && t.GetMethod("History") is not null && t.GetMethod("Trace") is not null
            && t.GetMethod("Verify") is not null && t.GetMethod("Export") is not null, "view model exposes all 5 service calls");
        check(t.GetProperty("Root") is not null, "view model exposes Root");
        var ap = t.GetMethod("Append")!.GetParameters();
        check(ap.Length == 4 && ap[0].ParameterType == typeof(string) && ap[1].ParameterType == typeof(string)
            && ap[2].ParameterType == typeof(bool) && ap[3].ParameterType == typeof(string)
            && ap[0].Name == "sourceKind" && ap[1].Name == "sourceId" && ap[2].Name == "confirm" && ap[3].Name == "reason",
            "Append forwards sourceKind/sourceId/confirm/reason");
        var hs = t.GetMethod("History")!.GetParameters();
        check(hs.Length == 9 && hs.All(p => p.ParameterType == typeof(string)) && hs[0].Name == "objectRef" && hs[8].Name == "actionId",
            "History forwards 9 string filters");
        var tr = t.GetMethod("Trace")!.GetParameters();
        check(tr.Length == 10 && tr.All(p => p.ParameterType == typeof(string)) && tr[0].Name == "recordId" && tr[9].Name == "actionId",
            "Trace forwards recordId + 9 string filters");
        var vf = t.GetMethod("Verify")!.GetParameters();
        check(vf.Length == 0, "Verify forwards no parameters");
        var ex = t.GetMethod("Export")!.GetParameters();
        check(ex.Length == 13 && ex[0].ParameterType == typeof(string) && ex[2].ParameterType == typeof(bool) && ex[3].ParameterType == typeof(string)
            && ex[0].Name == "format" && ex[1].Name == "outPath" && ex[2].Name == "confirm" && ex[3].Name == "reason"
            && ex[4].Name == "objectRef" && ex[12].Name == "actionId"
            && ex.All(p => p.ParameterType == typeof(string) || p.ParameterType == typeof(bool)),
            "Export forwards format/outPath/confirm/reason + 9 filters");
        var resp = Resp("{\"count\":\"1\"}");
        var call = new AiLedgerCall<AiLedgerHistoryView>(new AiLedgerHistoryView { Count = "1" }, resp);
        check(call.Value.Count == "1" && ReferenceEquals(call.Response, resp), "AiLedgerCall keeps typed view + CoreResponse envelope");
    }
}
