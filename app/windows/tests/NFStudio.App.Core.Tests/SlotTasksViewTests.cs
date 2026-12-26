using NFStudio.App.Core.Domain.SlotTasks;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：SlotTasksPage typed view / parser / 文案单测（不依赖 core/UI）。</summary>
internal static class SlotTasksViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            SlotsViews(check);
            TaskAndReportViews(check);
            CreateViews(check);
            ListViews(check);
            SubmitViews(check);
            AcceptViews(check);
            VerifyAndChainViews(check);
        }
        catch (Exception ex)
        {
            check(false, "SlotTasksViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string SlotJson = """
        {"mode":"template_unit","form_id":"cards","unit_id":"main","path":"units.main",
         "template_id":"tmpl_a","template_digest":"td_a","form_digest":"fd_a","slot_digest":"sd_a",
         "graph_id":null,"placement_id":null,"unit_prompt":"写卡片"}
        """;

    private const string TaskJson = """
        {
          "id":"st_1","task_digest":"td1","title":"简报",
          "slot":{"form_id":"cards","unit_id":"main","path":"units.main","template_id":"tmpl_a"},
          "input_refs":[{"kind":"source","id":"s1","digest":"d1"},7],
          "context_refs":[{"kind":"text","id":"c1","digest":"d2"}],
          "output_schema":{"type":"object","additionalProperties":false,"required":["text","n"],
            "properties":{"text":{"type":"string","description":"desc"},"n":{"type":"integer"}}},
          "constraints":[{"kind":"length_max","path":"$.text","value":700,"terms":["a","b"],"refs":["src_cost"]}],
          "acceptance":[{"id":"a1","kind":"contains","path":"$.text","fields":["text"],"text":"含引用"}]
        }
        """;

    private static void SlotsViews(Action<bool, string> check)
    {
        var json = """
            {
              "count":2,"slots_digest":"sd1","root":"/tmp/root",
              "slots":[
                {"mode":"template_unit","form_id":"cards","unit_id":"main","path":"units.main","template_id":"tmpl_a","slot_digest":"sd_a"},
                "skip",
                {"mode":"placement","form_id":"qa","unit_id":"brief","path":"brief","template_id":"tmpl_b","slot_digest":"sd_b"}
              ],
              "graphs":[
                {"id":"g1","path":"projections/g1.json","placements":3,"valid":true},
                {"id":null,"path":"x","placements":0,"valid":false,"error":"坏图"}
              ]
            }
            """;
        var v = SlotTaskParser.Slots(Resp(json));
        check(v is not null, "slots parsed");
        if (v is null) return;
        check(v.Slots.Count == 2 && v.Graphs.Count == 2, "slots/graphs object items only");
        check(v.Count == "2" && v.SlotsDigest == "sd1" && v.Root == "/tmp/root", "slots header S semantics");
        check(v.Slots[0].GraphId == "" && v.Slots[0].UnitPrompt == "", "slot null field -> empty");
        check(v.Graphs[1].Id == "" && v.Graphs[1].Valid == "false" && v.Graphs[1].Placements == "0" && v.Graphs[1].Error == "坏图", "graph S semantics");
        Eq(check, SlotTaskText.SlotsList(v),
            "可声明槽位 2 个 · slots_digest=sd1 · root=/tmp/root\n" +
            "  [template_unit] cards/main path=units.main template=tmpl_a slot_digest=sd_a\n" +
            "  [placement] qa/brief path=brief template=tmpl_b slot_digest=sd_b\n" +
            "  projection graph g1 valid=true placements=3\n" +
            "  projection graph  valid=false placements=0 · 坏图",
            "slots list text");
        check(SlotTaskParser.Slots(Resp("[]")) is null && SlotTaskParser.Slots(Resp("null")) is null, "slots non-object -> null");
    }

    private static void TaskAndReportViews(Action<bool, string> check)
    {
        var json = "{\"valid\":true,\"task_id\":\"st_1\",\"task_digest\":\"td1\",\"validate_digest\":\"vd1\",\"path\":null,\"slot\":" + SlotJson + ",\"task\":" + TaskJson + ",\"issues\":[" +
            "{\"severity\":\"warn\",\"code\":\"NF-STASK-010\",\"path\":\"$.x\",\"message\":\"小问题\",\"fix\":\"改\",\"rule_id\":\"r1\"}," +
            "{\"severity\":\"error\",\"code\":\"NF-STASK-011\",\"path\":\"$.y\",\"message\":\"错\",\"fix\":\"改2\",\"rule_id\":\"\"}," +
            "\"skip\"]}";
        var v = SlotTaskParser.Validate(Resp(json));
        check(v is not null, "validate parsed");
        if (v is null) return;
        check(v.Valid == "true" && v.TaskId == "st_1" && v.TaskDigest == "td1" && v.ValidateDigest == "vd1" && v.Path == "", "validate report fields");
        check(v.Task is not null && v.Slot is not null, "validate task/slot objects");
        check(v.Issues.Count == 2, "issues object items only (skip non-object)");
        var task = v.Task!;
        check(task.InputRefsCount == 2 && task.InputRefs.Count == 1, "input refs raw array count vs object items");
        check(task.ContextRefsCount == 1 && task.ContextRefs.Count == 1, "context refs count");
        check(task.InputRefs[0].Kind == "source" && task.InputRefs[0].Id == "s1" && task.InputRefs[0].Digest == "d1", "input ref fields");
        check(task.Slot is not null && task.Slot!.FormId == "cards" && task.Slot.TemplateId == "tmpl_a", "task slot ref");
        check(task.OutputSchema is not null && task.OutputSchema!.Type == "object" && task.OutputSchema.AdditionalProperties == "false", "output schema header");
        Eq(check, task.OutputSchema!.RequiredJson, "[\"text\",\"n\"]", "output schema required raw JSON");
        check(task.OutputSchema.Properties.Count == 2 && task.OutputSchema.Properties[1].Name == "n", "output schema properties order");
        check(task.OutputSchema.Properties[0].ValueJson == "{\"type\":\"string\",\"description\":\"desc\"}", "property value compact JSON");
        check(task.Constraints.Count == 1 && task.Constraints[0].Value == "700" && task.Constraints[0].TermsJson == "[\"a\",\"b\"]" && task.Constraints[0].RefsJson == "[\"src_cost\"]", "constraint fields / numeric S semantics");
        check(task.Acceptances.Count == 1 && task.Acceptances[0].FieldsJson == "[\"text\"]" && task.Acceptances[0].Text == "含引用", "acceptance fields");
        var expectedCard = string.Join("\n", new[] {
            "任务卡 st_1 · task_digest=td1 · title=简报",
            "  slot: form=cards · unit=main · path=units.main · template=tmpl_a",
            "  解析: mode=template_unit · graph= · placement= · template_digest=td_a · form_digest=fd_a · slot_digest=sd_a · prompt=写卡片",
            "  input_refs=2 · context_refs=1",
            "    in:  source:s1 digest=d1",
            "    ctx: text:c1 digest=d2",
            "  output_schema（closed 子集）: type=object · additionalProperties=false · required=[\"text\",\"n\"]",
            "    prop text: {\"type\":\"string\",\"description\":\"desc\"}",
            "    prop n: {\"type\":\"integer\"}",
            "  constraint length_max path=$.text value=700 terms=[\"a\",\"b\"] refs=[\"src_cost\"]",
            "  acceptance a1 · kind=contains · path=$.text fields=[\"text\"] text=含引用",
        });
        Eq(check, SlotTaskText.TaskCard(task, v.Slot), expectedCard, "task card text");
        Eq(check, SlotTaskText.IssueLine(v.Issues[0]), "[warn] NF-STASK-010 @ $.x · rule=r1 — 小问题 · fix: 改", "issue line with rule");
        Eq(check, SlotTaskText.IssueLine(v.Issues[1]), "[error] NF-STASK-011 @ $.y — 错 · fix: 改2", "issue line without rule");
        Eq(check, SlotTaskText.ValidateStatus(v), "validate: valid=true · task_id=st_1 · task_digest=td1 · validate_digest=vd1", "validate status line");
        // 空任务（create 成功但无 task 对象时旧页面用 new()）也按旧文案输出。
        Eq(check, SlotTaskText.TaskCard(new SlotTaskView(), null), "任务卡  · task_digest= · title=\n  input_refs=0 · context_refs=0", "empty task card");
        // stored 报告：有 path。
        var stored = SlotTaskParser.Show(Resp("{\"valid\":false,\"task_id\":\"st_2\",\"task_digest\":\"td2\",\"validate_digest\":\"vd2\",\"path\":\"/root/slot-tasks/st_2.json\",\"issues\":[]}"));
        check(stored is not null && stored!.Task is null && stored.Slot is null, "show report without task/slot");
        if (stored is not null)
            Eq(check, SlotTaskText.StoredStatus(stored), "stored: valid=false · task_id=st_2 · task_digest=td2 · path=/root/slot-tasks/st_2.json · validate_digest=vd2", "stored status line");
        check(SlotTaskParser.Validate(Resp("5")) is null, "validate non-object -> null");
        // 缺省字段按旧 S() 语义为空串 / [] 。
        var minimal = SlotTaskParser.Validate(Resp("{\"task\":{}}"));
        check(minimal is not null && minimal!.Task is not null && minimal.Task!.OutputSchema is null && minimal.Issues.Count == 0, "minimal task parsed");
        if (minimal is not null)
            Eq(check, SlotTaskText.TaskCard(minimal.Task!, null), "任务卡  · task_digest= · title=\n  input_refs=0 · context_refs=0", "minimal task card");
    }

    private static void CreateViews(Action<bool, string> check)
    {
        var ok = SlotTaskParser.Create(Resp("{\"action\":\"create\",\"ok\":true,\"already\":false,\"changed\":true,\"task_id\":\"st_1\",\"task_digest\":\"td1\",\"task_path\":\"slot-tasks/st_1.json\",\"task\":" + TaskJson + ",\"slot\":" + SlotJson + "}"));
        check(ok is not null && ok!.Action == "create" && ok.Ok, "create operation parsed");
        if (ok is not null)
            Eq(check, SlotTaskText.CreateSavedDigest(ok), "已保存任务：task_id=st_1 · task_digest=td1 · path=slot-tasks/st_1.json · already=false · changed=true", "create saved digest line");
        // 旧 PageUi.Truth 也接受字符串 true（大小写不敏感）；非布尔 true 为假。
        var strTrue = SlotTaskParser.Create(Resp("{\"action\":\"create\",\"ok\":\"TRUE\"}"));
        var strFalse = SlotTaskParser.Create(Resp("{\"action\":\"create\",\"ok\":\"yes\"}"));
        var num = SlotTaskParser.Create(Resp("{\"action\":\"create\",\"ok\":1}"));
        check(strTrue is not null && strTrue!.Ok, "create ok string true semantics");
        check(strFalse is not null && !strFalse!.Ok && num is not null && !num!.Ok, "create ok only true/string-true");
        var rejected = SlotTaskParser.Create(Resp("{\"valid\":false,\"task_id\":null,\"task_digest\":null,\"task\":null,\"slot\":null,\"issues\":[{\"severity\":\"error\",\"code\":\"NF-STASK-002\",\"path\":\"$.slot\",\"message\":\"无槽位\",\"fix\":\"补 slot\"}]}"));
        check(rejected is not null && rejected!.Action == "" && !rejected.Ok && rejected.Valid == "false" && rejected.Task is null && rejected.Issues.Count == 1, "create rejection report shape");
        if (rejected is not null)
            Eq(check, SlotTaskText.CreateRejectedDigest(rejected), "validate: valid=false · task_id= · task_digest=", "create rejected digest line");
        check(SlotTaskParser.Create(Resp("5")) is null, "create non-object -> null");
    }

    private static void ListViews(Action<bool, string> check)
    {
        var json = """
            {
              "count":3,"list_digest":"ld1","root":"/r",
              "tasks":[
                {"id":"st_1","accepted":true,"path":"slot-tasks/st_1.json","submissions_count":2,"acceptance_id":"acc_1","title":"A"},
                {"id":"st_2","accepted":"TRUE","path":"slot-tasks/st_2.json","submissions_count":0,"acceptance_id":null,"title":null},
                {"id":"st_3","accepted":"true","path":"slot-tasks/st_3.json","submissions_count":1,"acceptance_id":"acc_3","title":"C"},
                {"id":"st_4","accepted":false,"path":"slot-tasks/st_4.json","submissions_count":0,"acceptance_id":null,"title":"D"},
                "skip"
              ],
              "invalid":[{"path":"slot-tasks/bad.json","code":"bad_json","message":"坏文件"},"skip"]
            }
            """;
        var v = SlotTaskParser.List(Resp(json));
        check(v is not null, "list parsed");
        if (v is null) return;
        check(v.Tasks.Count == 4 && v.Invalid.Count == 1, "list object items only");
        check(v.Tasks[0].Accepted && v.Tasks[1].Accepted && v.Tasks[2].Accepted && !v.Tasks[3].Accepted, "list accepted Truth semantics");
        var expected = string.Join("\n", new[] {
            "槽位任务清单 3 个 · list_digest=ld1 · root=/r",
            "  st_1 [ACCEPTED 已入稿] path=slot-tasks/st_1.json submissions=2 acceptance=acc_1 title=A",
            "  st_2 [ACCEPTED 已入稿] path=slot-tasks/st_2.json submissions=0 acceptance= title=",
            "  st_3 [ACCEPTED 已入稿] path=slot-tasks/st_3.json submissions=1 acceptance=acc_3 title=C",
            "  st_4 [NOT ACCEPTED 未入稿] path=slot-tasks/st_4.json submissions=0 acceptance= title=D",
            "  [INVALID] slot-tasks/bad.json bad_json: 坏文件",
        });
        Eq(check, SlotTaskText.TaskList(v), expected, "task list text");
    }

    private static void SubmitViews(Action<bool, string> check)
    {
        var accepted = SlotTaskParser.Submit(Resp("{\"id\":\"sub_1\",\"status\":\"accepted\",\"submission_digest\":\"sd1\",\"output_digest\":\"od1\",\"task_id\":\"st_1\",\"task_digest\":\"td1\",\"model\":{\"provider\":\"acme\",\"name\":\"m\"},\"checks\":[{\"id\":\"c1\",\"kind\":\"schema\",\"verdict\":\"pass\",\"path\":\"$\",\"message\":\"ok\"},5],\"issues\":[{\"severity\":\"info\",\"code\":\"NF-STASK-012\",\"path\":\"$\",\"message\":\"m\",\"fix\":\"f\"}]}"));
        check(accepted is not null, "submission parsed");
        if (accepted is not null)
        {
            check(accepted.Status == "accepted" && accepted.Id == "sub_1" && accepted.SubmissionDigest == "sd1" && accepted.OutputDigest == "od1", "submission identity fields");
            check(accepted.TaskId == "st_1" && accepted.TaskDigest == "td1", "submission task fields");
            Eq(check, accepted.ModelJson, "{\"provider\":\"acme\",\"name\":\"m\"}", "submission model raw JSON");
            check(accepted.Checks.Count == 1 && accepted.Checks[0].Id == "c1" && accepted.Checks[0].Kind == "schema" && accepted.Checks[0].Verdict == "pass" && accepted.Checks[0].Path == "$" && accepted.Checks[0].Message == "ok", "submission checks");
            check(accepted.Issues.Count == 1 && accepted.Issues[0].Code == "NF-STASK-012", "submission issues");
        }
        var rejected = SlotTaskParser.Submit(Resp("{\"status\":\"rejected\",\"id\":\"sub_2\"}"));
        check(rejected is not null && rejected!.Status == "rejected" && rejected.ModelJson == "null", "rejected submission model null fallback");
        check(SlotTaskParser.Submit(Resp("{\"status\":null,\"id\":\"sub_3\"}")) is null, "submission status null -> null (old is not null check)");
        check(SlotTaskParser.Submit(Resp("{\"id\":\"sub_4\"}")) is null, "submission missing status -> null");
        check(SlotTaskParser.Submit(Resp("\"x\"")) is null, "submission non-object -> null");
    }

    private static void AcceptViews(Action<bool, string> check)
    {
        var ok = SlotTaskParser.Accept(Resp("{\"action\":\"accept\",\"ok\":true,\"already\":true,\"changed\":false,\"task_id\":\"st_1\",\"task_digest\":\"td1\",\"acceptance_id\":\"acc_1\",\"acceptance_digest\":\"ad1\",\"submission_id\":\"sub_1\",\"submission_digest\":\"sd1\",\"submission_path\":\"slot-task-submissions/sub_1.json\",\"acceptance_path\":\"slot-task-acceptances/acc_1.json\",\"slot\":" + SlotJson + ",\"task\":" + TaskJson + "}"));
        check(ok is not null && ok!.Action == "accept" && ok.Submission is null, "accept operation parsed without submission");
        if (ok is not null)
        {
            check(ok.SlotDigest == "sd_a" && ok.Slot is not null && ok.Task is not null, "accept slot/task parsed");
            check(ok.SubmissionPath == "slot-task-submissions/sub_1.json" && ok.AcceptancePath == "slot-task-acceptances/acc_1.json", "accept paths");
            Eq(check, SlotTaskText.AcceptDigest(ok), "入稿成功：acceptance_id=acc_1 · acceptance_digest=ad1 · submission_id=sub_1 · submission_digest=sd1 · task_id=st_1 · task_digest=td1 · already=true · changed=false", "accept digest line");
        }
        var rejected = SlotTaskParser.Accept(Resp("{\"status\":\"rejected\",\"id\":\"sub_9\",\"issues\":[{\"severity\":\"error\",\"code\":\"NF-STASK-020\",\"path\":\"$.text\",\"message\":\"缺引用\",\"fix\":\"补引用\"}]}"));
        check(rejected is not null && rejected!.Action == "" && rejected.Submission is not null && rejected.Submission!.Status == "rejected", "accept rejected submission parsed");
        check(rejected is not null && rejected!.Submission is not null && rejected.Submission!.Issues.Count == 1, "accept rejected submission issues");
        // slot 非对象时旧表达式 S((r["slot"] as JsonObject)?["slot_digest"]) 为空串。
        var noSlot = SlotTaskParser.Accept(Resp("{\"action\":\"accept\",\"slot\":\"x\"}"));
        check(noSlot is not null && noSlot!.Slot is null && noSlot.SlotDigest == "", "accept non-object slot -> empty digest");
    }

    private static void VerifyAndChainViews(Action<bool, string> check)
    {
        var verify = SlotTaskParser.Verify(Resp("{\"kind\":\"task\",\"ok\":true,\"verdict\":\"pass\",\"digest\":\"d1\",\"declared_digest\":\"d2\",\"digest_match\":true,\"schema_ok\":true,\"slot_resolves\":true,\"stale\":false,\"checked\":3,\"verify_digest\":\"vd\",\"issues\":[]}"));
        check(verify is not null, "verify parsed");
        if (verify is not null)
            Eq(check, SlotTaskText.VerifyDigest(verify), "verify: kind=task · ok=true · verdict=pass · digest=d1 · declared=d2 · digest_match=true · schema_ok=true · slot_resolves=true · stale=false · checked=3 · verify_digest=vd", "verify digest line");
        var verifyNull = SlotTaskParser.Verify(Resp("{\"kind\":\"submission\",\"ok\":false,\"verdict\":\"fail\",\"digest\":null,\"declared_digest\":null,\"digest_match\":null,\"schema_ok\":null,\"slot_resolves\":null,\"stale\":null,\"checked\":null,\"verify_digest\":\"vd2\",\"issues\":[{\"severity\":\"error\",\"code\":\"NF-STASK-040\",\"path\":\"$\",\"message\":\"被改\",\"fix\":\"重存\"}]}"));
        check(verifyNull is not null && verifyNull!.Digest == "" && verifyNull.DigestMatch == "" && verifyNull.Checked == "" && verifyNull.Issues.Count == 1, "verify null fields -> empty S text");
        var chainJson = """
            {
              "task_id":"st_1","task_digest":"td1","chain_digest":"cd1","accepted":true,
              "slot":{"mode":"template_unit","form_id":"cards","unit_id":"main","path":"units.main","template_id":"tmpl_a","slot_digest":"sd_a"},
              "submissions":[{"id":"sub_1","status":"accepted","valid":true,"output_digest":"od1","model":{"name":"m"},"submitted_at":"2026-12-25T00:00:00Z","path":"slot-task-submissions/sub_1.json"}],
              "acceptance":{"id":"acc_1","acceptance_digest":"ad1","submission_id":"sub_1","by":"studio","accepted_at":"2026-12-25T00:01:00Z"},
              "issues":[]
            }
            """;
        var chain = SlotTaskParser.Chain(Resp(chainJson));
        check(chain is not null && chain!.AcceptedBool && chain.AcceptedText == "true", "chain accepted parsed");
        if (chain is not null)
        {
            check(chain.Submissions.Count == 1 && chain.Submissions[0].ModelJson == "{\"name\":\"m\"}" && chain.Submissions[0].Valid == "true", "chain submission row");
            check(chain.Acceptance is not null && chain.Acceptance!.Id == "acc_1" && chain.Acceptance.By == "studio", "chain acceptance row");
            var expected = string.Join("\n", new[] {
                "追溯链 task→slot→submission→acceptance: accepted=true · task_id=st_1 · task_digest=td1 · chain_digest=cd1",
                "  slot: mode=template_unit · cards/main path=units.main template=tmpl_a · slot_digest=sd_a",
                "  submission sub_1 status=accepted valid=true output_digest=od1 model={\"name\":\"m\"} submitted_at=2026-12-25T00:00:00Z (slot-task-submissions/sub_1.json)",
                "  acceptance acc_1 · acceptance_digest=ad1 · submission=sub_1 · by=studio · accepted_at=2026-12-25T00:01:00Z",
            });
            Eq(check, SlotTaskText.ChainList(chain), expected, "chain list text");
        }
        var empty = SlotTaskParser.Chain(Resp("{\"accepted\":false,\"task_id\":\"st_x\",\"task_digest\":\"tdx\",\"chain_digest\":\"cdx\",\"slot\":null,\"submissions\":[],\"acceptance\":null,\"issues\":[]}"));
        check(empty is not null && !empty!.AcceptedBool && empty.AcceptedText == "false", "chain not accepted");
        if (empty is not null)
            Eq(check, SlotTaskText.ChainList(empty), "追溯链 task→slot→submission→acceptance: accepted=false · task_id=st_x · task_digest=tdx · chain_digest=cdx\n  acceptance: (无 —— 尚未 accepted/入稿)", "chain empty acceptance line");
        check(SlotTaskParser.Chain(Resp("false")) is null, "chain non-object -> null");
    }
}
