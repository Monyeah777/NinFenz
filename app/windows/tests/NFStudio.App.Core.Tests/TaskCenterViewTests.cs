using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.TaskCenter;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：TaskCenterPage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / PageUi.Truth / as 对象 / is 数组 / Count 的读取语义。</summary>
internal static class TaskCenterViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            TaskShape(check);
            OperationShape(check);
            ListingShape(check);
            LogsShape(check);
            VerifyShape(check);
            ViewModelRules(check);
            BoundaryShape(check);
        }
        catch (Exception ex)
        {
            check(false, "TaskCenterViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse ErrorResp() =>
        CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-TC-001\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}");

    private static JsonElement El(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static string LegacyS(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch (InvalidOperationException) { return node.ToJsonString(); }
    }

    private static bool LegacyTruth(JsonNode? node)
    {
        if (node is null) return false;
        if (node is JsonValue v)
        {
            try { if (v.TryGetValue<bool>(out var b)) return b; } catch (InvalidOperationException) { }
            try { if (v.TryGetValue<string>(out var s)) return string.Equals(s, "true", StringComparison.OrdinalIgnoreCase); } catch (InvalidOperationException) { }
        }
        return false;
    }

    private static bool Throws<T>(Action action) where T : Exception
    {
        try { action(); return false; }
        catch (T) { return true; }
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        foreach (var json in new[]
        {
            "null", "\"hi\"", "12", "1.5", "true", "false",
            "{\"b\":2,\"a\":1}", "[1,true,\"x\"]", "\"中文\\n\""
        })
        {
            var legacy = LegacyS(JsonNode.Parse(json));
            check(TaskCenterText.Text(El(json)) == legacy, "taskcenter text matches legacy S: " + json);
        }
        check(TaskCenterText.Text((JsonElement?)null) == "", "taskcenter text missing null empty");
        check(TaskCenterText.Text(El("null")) == "", "taskcenter text json null empty");
        check(TaskCenterText.Text(El("\"hi\"")) == "hi", "taskcenter text string raw");
        check(TaskCenterText.Text(El("12")) == "12", "taskcenter text number");
        check(TaskCenterText.Text(El("true")) == "true", "taskcenter text bool");
        check(TaskCenterText.Text(El("{\"b\":2,\"a\":1}")) == "{\"b\":2,\"a\":1}", "taskcenter text object compact json");
        check(TaskCenterText.Text(El("[1,true,\"x\"]")) == "[1,true,\"x\"]", "taskcenter text array compact json");

        var obj = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1},\"arr\":[1,2]}");
        check(TaskCenterText.Text(obj, "a") == "x", "taskcenter str string raw");
        check(TaskCenterText.Text(obj, "n") == "3", "taskcenter str number text");
        check(TaskCenterText.Text(obj, "b") == "false", "taskcenter str bool text");
        check(TaskCenterText.Text(obj, "o") == "{\"k\":1}", "taskcenter str object compact");
        check(TaskCenterText.Text(obj, "arr") == "[1,2]", "taskcenter str array compact");
        check(TaskCenterText.Text(obj, "missing") == "", "taskcenter str missing empty");
        check(TaskCenterText.Text(El("[]"), "a") == "", "taskcenter str non-object empty");

        foreach (var json in new[]
        {
            "null", "true", "false", "\"true\"", "\"TRUE\"", "\"True\"", "\"false\"",
            "\"yes\"", "1", "0", "{}", "[]", "\"\""
        })
        {
            check(TaskCenterText.Truth(El(json)) == LegacyTruth(JsonNode.Parse(json)), "taskcenter truth matches legacy: " + json);
        }
        check(TaskCenterText.Truth(obj, "missing") == false, "taskcenter truth missing false");
        check(TaskCenterText.Truth(El("{\"b\":true}"), "b"), "taskcenter truth obj bool true");
        check(TaskCenterText.Truth(El("{\"b\":\"true\"}"), "b"), "taskcenter truth obj string true");
        check(!TaskCenterText.Truth(El("{\"b\":\"false\"}"), "b"), "taskcenter truth obj string false");

        check(TaskCenterText.Object(El("{\"progress\":{\"a\":1}}"), "progress") is not null, "taskcenter object helper");
        check(TaskCenterText.Object(El("{\"progress\":[]}"), "progress") is null, "taskcenter object helper non-object null");
        check(TaskCenterText.Object(El("{\"progress\":null}"), "progress") is null, "taskcenter object helper null null");
        check(TaskCenterText.IsNull(El("{\"r\":null}"), "r"), "taskcenter is null json null true");
        check(TaskCenterText.IsNull(El("{}"), "r"), "taskcenter is null missing true");
        check(!TaskCenterText.IsNull(El("{\"r\":\"\"}"), "r"), "taskcenter is null empty string false");
        check(!TaskCenterText.IsNull(El("{\"r\":0}"), "r"), "taskcenter is null number false");
        check(TaskCenterText.ArrayCount(El("{\"a\":[\"x\",1,null]}"), "a") == 3, "taskcenter array count raw");
        check(TaskCenterText.ArrayCount(El("{\"a\":{}}"), "a") == 0, "taskcenter array count non-array zero");
        var items = TaskCenterText.ArrayItems(El("{\"a\":[{\"k\":1},\"x\",null]}"), "a");
        check(items.Count == 3, "taskcenter array items keeps all elements");
        check(items[0].GetProperty("k").GetInt32() == 1, "taskcenter array items keeps object");
        check(TaskCenterText.Text(items[1], "k") == "", "taskcenter array items scalar reads empty");
        check(TaskCenterText.ArrayItems(El("{\"a\":{}}"), "a").Count == 0, "taskcenter array items non-array empty");

        check(TaskCenterText.Root(Resp("{\"a\":1}")) is not null, "taskcenter root object element");
        check(TaskCenterText.Root(Resp("[]")) is null, "taskcenter root array null");
        check(TaskCenterText.Root(Resp("\"x\"")) is null, "taskcenter root scalar null");
        check(TaskCenterText.Root(ErrorResp()) is null, "taskcenter root error envelope null");
    }

    private static void TaskShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-center/1","id":"tc_0123456789abcdef","kind":"import","title":"导入任务","submitted_via":"studio",
             "status":"failed",
             "progress":{"current":2,"total":4,"percent":50,"message":"失败于步骤 3/4: write-artifact"},
             "steps":[
               {"index":0,"name":"read-input","status":"done","started_at":"T1","finished_at":"T2","message":"ok detail"},
               {"index":1,"name":"normalize","status":"failed","message":"[NF-X] boom","started_at":"T3","finished_at":"T4"},
               {"index":2,"name":"write-artifact","status":"pending"}
             ],
             "logs":[
               {"seq":0,"at":"T1","level":"info","message":"task submitted via studio: kind=import title=导入任务"},
               {"seq":1,"at":"T2","level":"error","message":"failed","step":1}
             ],
             "error":{"code":"NF-TC-101","message":"导出失败","fix":"补输入","step":1},
             "attempt":2,"retry_of":"tc_parent",
             "artifacts":[{"kind":"import","path":"task-center/artifacts/tc_x/result.json","digest":"abc123","label":"导入结果","step":2,"bytes":1234}],
             "cancel_requested":false,"created_at":"T0","updated_at":"T5","task_digest":"td"}
            """;
        var task = TaskCenterViewParser.Task(Resp(json));
        check(task is not null, "taskcenter task parsed");
        if (task is null) return;
        check(task.Id == "tc_0123456789abcdef", "taskcenter task id");
        check(task.Kind == "import", "taskcenter task kind");
        check(task.Title == "导入任务", "taskcenter task title");
        check(task.SubmittedVia == "studio", "taskcenter task submitted_via");
        check(task.Status == "failed", "taskcenter task status");
        check(task.Attempt == "2", "taskcenter task attempt text");
        check(task.RetryOf == "tc_parent" && !task.RetryOfIsNull, "taskcenter task retry_of text");
        check(task.TaskDigest == "td", "taskcenter task digest");
        check(task.CreatedAt == "T0" && task.UpdatedAt == "T5", "taskcenter task timestamps");
        check(task.CancelRequested == "false", "taskcenter task cancel_requested text");
        check(task.Progress is not null, "taskcenter task progress parsed");
        check(task.Progress!.Current == "2" && task.Progress.Total == "4", "taskcenter task progress current total");
        check(task.Progress.Percent == "50", "taskcenter task progress percent text");
        check(task.Progress.Message == "失败于步骤 3/4: write-artifact", "taskcenter task progress message");
        check(task.Steps.Count == 3, "taskcenter task steps count");
        check(task.Steps[0].Index == "0" && task.Steps[0].Name == "read-input" && task.Steps[0].Status == "done", "taskcenter task step fields");
        check(task.Steps[0].StartedAt == "T1" && task.Steps[0].FinishedAt == "T2" && task.Steps[0].Message == "ok detail", "taskcenter task step timestamps message");
        check(task.Steps[1].Message == "[NF-X] boom", "taskcenter task step failed message");
        check(task.Steps[2].Message == "" && task.Steps[2].StartedAt == "" && task.Steps[2].FinishedAt == "", "taskcenter task step missing fields empty");
        check(task.Error is not null, "taskcenter task error parsed");
        check(task.Error!.Code == "NF-TC-101" && task.Error.Message == "导出失败", "taskcenter task error code message");
        check(task.Error.Fix == "补输入" && task.Error.Step == "1", "taskcenter task error fix step");
        check(task.Artifacts.Count == 1, "taskcenter task artifacts count");
        check(task.Artifacts[0].Kind == "import" && task.Artifacts[0].Path == "task-center/artifacts/tc_x/result.json", "taskcenter task artifact kind path");
        check(task.Artifacts[0].Digest == "abc123" && task.Artifacts[0].Label == "导入结果", "taskcenter task artifact digest label");
        check(task.Artifacts[0].Bytes == "1234" && task.Artifacts[0].Step == "2", "taskcenter task artifact bytes step text");
        check(task.Logs.Count == 2, "taskcenter task logs count");
        check(task.Logs[0].Seq == "0" && task.Logs[0].At == "T1" && task.Logs[0].Level == "info", "taskcenter task log fields");
        check(task.Logs[0].Message == "task submitted via studio: kind=import title=导入任务", "taskcenter task log message");
        check(task.Logs[0].Step == "", "taskcenter task log missing step empty");
        check(task.Logs[1].Step == "1", "taskcenter task log step text");

        var empty = TaskCenterViewParser.Task(Resp("{}"));
        check(empty is not null, "taskcenter task defaults parsed");
        if (empty is not null)
        {
            check(empty.Id == "" && empty.Title == "" && empty.TaskDigest == "", "taskcenter task defaults empty");
            check(empty.Progress is null && empty.Error is null, "taskcenter task missing progress error null");
            check(empty.Steps.Count == 0 && empty.Artifacts.Count == 0 && empty.Logs.Count == 0, "taskcenter task missing arrays empty");
            check(empty.RetryOf == "" && empty.RetryOfIsNull, "taskcenter task missing retry_of null");
        }
        var nullRetry = TaskCenterViewParser.Task(Resp("{\"retry_of\":null}"));
        check(nullRetry is not null && nullRetry.RetryOfIsNull && nullRetry.RetryOf == "", "taskcenter task null retry_of null");
        var emptyRetry = TaskCenterViewParser.Task(Resp("{\"retry_of\":\"\"}"));
        check(emptyRetry is not null && !emptyRetry.RetryOfIsNull && emptyRetry.RetryOf == "", "taskcenter task empty retry_of not null");
        var numberRetry = TaskCenterViewParser.Task(Resp("{\"retry_of\":7}"));
        check(numberRetry is not null && !numberRetry.RetryOfIsNull && numberRetry.RetryOf == "7", "taskcenter task number retry_of text");

        var nonObjectProgress = TaskCenterViewParser.Task(Resp("{\"progress\":\"oops\",\"error\":[],\"steps\":{},\"artifacts\":7,\"logs\":null}"));
        check(nonObjectProgress is not null, "taskcenter task non-object fields parsed");
        if (nonObjectProgress is not null)
        {
            check(nonObjectProgress.Progress is null, "taskcenter task non-object progress null");
            check(nonObjectProgress.Error is null, "taskcenter task non-object error null");
            check(nonObjectProgress.Steps.Count == 0 && nonObjectProgress.Artifacts.Count == 0 && nonObjectProgress.Logs.Count == 0, "taskcenter task non-array lists empty");
        }
        var mixed = TaskCenterViewParser.Task(Resp("{\"steps\":[{\"index\":1},\"junk\",null]}"));
        check(mixed is not null && mixed.Steps.Count == 3, "taskcenter task steps keep non-object entries");
        if (mixed is not null)
        {
            check(mixed.Steps[0].Index == "1", "taskcenter task steps object field");
            check(mixed.Steps[1].Index == "" && mixed.Steps[2].Index == "", "taskcenter task steps non-object read empty");
        }
    }

    private static void OperationShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-center-operation/1","action":"run","ok":true,"changed":true,"already":false,
             "cancelled":false,"refused":false,"reason":"task_failed","receipt_digest":"rd",
             "task":{"id":"tc_op","kind":"ai","title":"t","submitted_via":"studio","status":"succeeded",
               "progress":{"current":4,"total":4,"percent":100,"message":"全部步骤完成"},"steps":[],"logs":[],
               "error":null,"attempt":1,"retry_of":null,"artifacts":[],"cancel_requested":false,
               "created_at":"T0","updated_at":"T1","task_digest":"td"}}
            """;
        var op = TaskCenterViewParser.Operation(Resp(json));
        check(op is not null, "taskcenter operation parsed");
        if (op is null) return;
        check(op.Schema == "nf-task-center-operation/1", "taskcenter operation schema");
        check(op.Action == "run", "taskcenter operation action");
        check(op.Ok == "true" && op.OkValue, "taskcenter operation ok text and truth");
        check(op.Changed == "true" && op.Already == "false", "taskcenter operation changed already text");
        check(op.Cancelled == "false" && op.Refused == "false", "taskcenter operation cancelled refused text");
        check(op.Reason == "task_failed", "taskcenter operation reason");
        check(op.ReceiptDigest == "rd", "taskcenter operation receipt digest");
        check(op.Task is not null && op.Task.Id == "tc_op" && op.Task.Status == "succeeded", "taskcenter operation task parsed");
        check(op.Task is not null && op.Task.RetryOfIsNull && op.Task.Error is null, "taskcenter operation task null fields");

        var taskNotObject = TaskCenterViewParser.Operation(Resp("{\"task\":\"oops\",\"action\":\"cancel\"}"));
        check(taskNotObject is not null && taskNotObject.Task is null && taskNotObject.Action == "cancel", "taskcenter operation non-object task null");
        var defaults = TaskCenterViewParser.Operation(Resp("{}"));
        check(defaults is not null && defaults.Task is null && defaults.Ok == "" && !defaults.OkValue, "taskcenter operation defaults empty");
        var stringTrue = TaskCenterViewParser.Operation(Resp("{\"ok\":\"TRUE\"}"));
        check(stringTrue is not null && stringTrue.OkValue && stringTrue.Ok == "TRUE", "taskcenter operation string truth true");
        var numberOk = TaskCenterViewParser.Operation(Resp("{\"ok\":1}"));
        check(numberOk is not null && !numberOk.OkValue && numberOk.Ok == "1", "taskcenter operation number ok text not truth");
        var nullReason = TaskCenterViewParser.Operation(Resp("{\"reason\":null,\"already\":false}"));
        check(nullReason is not null && nullReason.Reason == "" && nullReason.Already == "false", "taskcenter operation null reason empty");
    }

    private static void ListingShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-center-list/1","filter":{"kind":null,"status":"failed","submitted_via":null},
             "total":3,"count":2,"tasks":[
               {"id":"tc_a","kind":"import","title":"A","submitted_via":"studio","status":"succeeded",
                "progress":{"current":4,"total":4,"percent":100,"message":"全部步骤完成"},
                "attempt":1,"retry_of":null,"created_at":"T","updated_at":"T","task_digest":"d1"},
               {"id":"tc_b","kind":"ai","title":"B","submitted_via":"cli","status":"queued",
                "progress":{"current":0,"total":4,"percent":0,"message":"已排队，等待 run"},
                "attempt":2,"retry_of":"tc_a","created_at":"T","updated_at":"T","task_digest":"d2"}
             ],
             "invalid":[{"path":"task-center/tasks/tc_bad.json","code":"NF-TC-003","message":"bad"},"junk"],
             "list_digest":"ld"}
            """;
        var list = TaskCenterViewParser.Listing(Resp(json));
        check(list is not null, "taskcenter list parsed");
        if (list is null) return;
        check(list.Total == "3" && list.Count == "2", "taskcenter list total count text");
        check(list.ListDigest == "ld", "taskcenter list digest");
        check(list.InvalidCount == 2, "taskcenter list invalid count raw");
        check(list.Invalid.Count == 2, "taskcenter list invalid keeps all entries");
        check(list.Invalid[0].Path == "task-center/tasks/tc_bad.json" && list.Invalid[0].Code == "NF-TC-003", "taskcenter list invalid fields");
        check(list.Invalid[0].Message == "bad" && list.Invalid[0].Fix == "", "taskcenter list invalid missing fix empty");
        check(list.Invalid[1].Code == "" && list.Invalid[1].Path == "", "taskcenter list invalid non-object read empty");
        check(list.Tasks.Count == 2, "taskcenter list tasks count");
        var first = list.Tasks[0];
        check(first.Id == "tc_a" && first.Kind == "import" && first.Title == "A", "taskcenter list entry id kind title");
        check(first.SubmittedVia == "studio" && first.Status == "succeeded", "taskcenter list entry via status");
        check(first.Attempt == "1" && first.RetryOf == "" && first.RetryOfIsNull, "taskcenter list entry attempt retry_of null");
        check(first.CreatedAt == "T" && first.UpdatedAt == "T" && first.TaskDigest == "d1", "taskcenter list entry timestamps digest");
        check(first.Progress is not null && first.Progress.Current == "4" && first.Progress.Total == "4", "taskcenter list entry progress");
        check(first.Progress!.Percent == "100" && first.Progress.Message == "全部步骤完成", "taskcenter list entry progress percent message");
        var second = list.Tasks[1];
        check(second.RetryOf == "tc_a" && !second.RetryOfIsNull, "taskcenter list entry retry_of text");
        check(second.Progress is not null && second.Progress.Current == "0" && second.Progress.Percent == "0", "taskcenter list entry queued progress");

        var defaults = TaskCenterViewParser.Listing(Resp("{}"));
        check(defaults is not null, "taskcenter list defaults parsed");
        if (defaults is not null)
        {
            check(defaults.Total == "" && defaults.Count == "" && defaults.ListDigest == "", "taskcenter list defaults empty");
            check(defaults.InvalidCount == 0 && defaults.Invalid.Count == 0 && defaults.Tasks.Count == 0, "taskcenter list defaults no arrays");
        }
        var nonArray = TaskCenterViewParser.Listing(Resp("{\"tasks\":{},\"invalid\":{\"a\":1}}"));
        check(nonArray is not null && nonArray.Tasks.Count == 0 && nonArray.InvalidCount == 0 && nonArray.Invalid.Count == 0, "taskcenter list non-array zero");
        var mixed = TaskCenterViewParser.Listing(Resp("{\"tasks\":[{\"id\":\"x\"},\"junk\",null]}"));
        check(mixed is not null && mixed.Tasks.Count == 3, "taskcenter list tasks keep non-object entries");
        if (mixed is not null)
        {
            check(mixed.Tasks[0].Id == "x" && mixed.Tasks[0].Progress is null, "taskcenter list task object only fields");
            check(mixed.Tasks[1].Id == "" && mixed.Tasks[2].Id == "", "taskcenter list task non-object read empty");
        }
    }

    private static void LogsShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-center-log/1","task_id":"tc_x","status":"failed","level":"error","total":10,"count":2,
             "logs":[{"seq":8,"at":"T8","level":"error","message":"boom","step":3},
                     {"seq":9,"at":"T9","level":"warn","message":"warn msg"}],
             "truncated":true,"task_digest":"td","log_digest":"ld"}
            """;
        var logs = TaskCenterViewParser.Logs(Resp(json));
        check(logs is not null, "taskcenter logs parsed");
        if (logs is null) return;
        check(logs.Schema == "nf-task-center-log/1" && logs.TaskId == "tc_x", "taskcenter logs schema task_id");
        check(logs.Status == "failed" && logs.Level == "error", "taskcenter logs status level");
        check(logs.Total == "10" && logs.Count == "2", "taskcenter logs total count text");
        check(logs.Truncated == "true" && logs.TaskDigest == "td" && logs.LogDigest == "ld", "taskcenter logs truncated digests");
        check(logs.Logs.Count == 2, "taskcenter logs entries count");
        check(logs.Logs[0].Seq == "8" && logs.Logs[0].At == "T8" && logs.Logs[0].Level == "error", "taskcenter logs entry fields");
        check(logs.Logs[0].Message == "boom" && logs.Logs[0].Step == "3", "taskcenter logs entry message step");
        check(logs.Logs[1].Seq == "9" && logs.Logs[1].Level == "warn" && logs.Logs[1].Step == "", "taskcenter logs entry missing step empty");

        var defaults = TaskCenterViewParser.Logs(Resp("{}"));
        check(defaults is not null, "taskcenter logs defaults parsed");
        if (defaults is not null)
        {
            check(defaults.TaskId == "" && defaults.Status == "" && defaults.Level == "", "taskcenter logs defaults empty");
            check(defaults.Total == "" && defaults.Count == "" && defaults.Truncated == "" && defaults.LogDigest == "", "taskcenter logs defaults numeric digest empty");
            check(defaults.Logs.Count == 0, "taskcenter logs defaults no entries");
        }
        var nullLevel = TaskCenterViewParser.Logs(Resp("{\"level\":null,\"logs\":{}}"));
        check(nullLevel is not null && nullLevel.Level == "" && nullLevel.Logs.Count == 0, "taskcenter logs null level non-array empty");
    }

    private static void VerifyShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-task-center-verify/1","task_id":"tc_x","ok":true,"task_digest":"td",
             "recomputed_task_digest":"td2",
             "artifacts":[
               {"path":"task-center/artifacts/tc_x/export.json","digest":"d","exists":true,"actual_digest":"d","ok":true},
               {"path":"task-center/artifacts/tc_x/missing.json","digest":"d2","exists":false,"actual_digest":null,"ok":false}
             ],
             "events_checked":5,"events_ok":true,
             "issues":[{"severity":"error","code":"NF-TC-031","path":"$.events[0]","message":"broken","fix":"do not edit"}],
             "verify_digest":"vd"}
            """;
        var verify = TaskCenterViewParser.Verify(Resp(json));
        check(verify is not null, "taskcenter verify parsed");
        if (verify is null) return;
        check(verify.Schema == "nf-task-center-verify/1" && verify.TaskId == "tc_x", "taskcenter verify schema task_id");
        check(verify.Ok == "true" && verify.OkValue, "taskcenter verify ok text truth");
        check(verify.TaskDigest == "td" && verify.RecomputedTaskDigest == "td2", "taskcenter verify digests");
        check(verify.EventsChecked == "5" && verify.EventsOk == "true", "taskcenter verify events text");
        check(verify.VerifyDigest == "vd", "taskcenter verify digest");
        check(verify.Artifacts.Count == 2, "taskcenter verify artifacts count");
        check(verify.Artifacts[0].Path == "task-center/artifacts/tc_x/export.json" && verify.Artifacts[0].Digest == "d", "taskcenter verify artifact path digest");
        check(verify.Artifacts[0].Exists == "true" && verify.Artifacts[0].Ok == "true" && verify.Artifacts[0].ActualDigest == "d", "taskcenter verify artifact flags text");
        check(verify.Artifacts[1].Exists == "false" && verify.Artifacts[1].Ok == "false" && verify.Artifacts[1].ActualDigest == "", "taskcenter verify artifact null actual empty");
        check(verify.Issues.Count == 1, "taskcenter verify issues count");
        check(verify.Issues[0].Code == "NF-TC-031" && verify.Issues[0].Path == "$.events[0]", "taskcenter verify issue code path");
        check(verify.Issues[0].Message == "broken" && verify.Issues[0].Fix == "do not edit", "taskcenter verify issue message fix");

        var defaults = TaskCenterViewParser.Verify(Resp("{}"));
        check(defaults is not null && defaults.Ok == "" && !defaults.OkValue, "taskcenter verify defaults empty");
        if (defaults is not null)
        {
            check(defaults.Artifacts.Count == 0 && defaults.Issues.Count == 0, "taskcenter verify defaults no lists");
        }
        var stringTrue = TaskCenterViewParser.Verify(Resp("{\"ok\":\"true\"}"));
        check(stringTrue is not null && stringTrue.OkValue && stringTrue.Ok == "true", "taskcenter verify string truth true");
        var stringUpper = TaskCenterViewParser.Verify(Resp("{\"ok\":\"TRUE\"}"));
        check(stringUpper is not null && stringUpper.OkValue && stringUpper.Ok == "TRUE", "taskcenter verify string truth case insensitive");
        var stringFalse = TaskCenterViewParser.Verify(Resp("{\"ok\":\"false\"}"));
        check(stringFalse is not null && !stringFalse.OkValue && stringFalse.Ok == "false", "taskcenter verify string false not truth");
        var numberOk = TaskCenterViewParser.Verify(Resp("{\"ok\":1}"));
        check(numberOk is not null && !numberOk.OkValue && numberOk.Ok == "1", "taskcenter verify number ok text not truth");
        var nonArray = TaskCenterViewParser.Verify(Resp("{\"artifacts\":{},\"issues\":{},\"events_ok\":true}"));
        check(nonArray is not null && nonArray.Artifacts.Count == 0 && nonArray.Issues.Count == 0 && nonArray.EventsOk == "true", "taskcenter verify non-array lists empty");
        var mixed = TaskCenterViewParser.Verify(Resp("{\"issues\":[{\"code\":\"x\"},\"junk\",null],\"artifacts\":[\"junk\",null]}"));
        check(mixed is not null && mixed.Issues.Count == 3 && mixed.Artifacts.Count == 2, "taskcenter verify lists keep non-object entries");
        if (mixed is not null)
        {
            check(mixed.Issues[0].Code == "x" && mixed.Issues[1].Code == "" && mixed.Issues[2].Code == "", "taskcenter verify issue non-object read empty");
            check(mixed.Artifacts[0].Path == "" && mixed.Artifacts[1].Ok == "", "taskcenter verify artifact non-object read empty");
        }
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new TaskCenterPageViewModel();
        check(vm.TaskIds.Count == 0 && vm.CurrentTask is null && vm.Listing is null, "taskcenter vm starts empty");
        check(vm.CurrentLogs is null && vm.Verification is null, "taskcenter vm starts empty logs verify");
        check(vm.TaskIdAt(-1) == "" && vm.TaskIdAt(0) == "" && vm.TaskIdAt(99) == "", "taskcenter vm task id out of range empty");

        var list = TaskCenterViewParser.Listing(Resp("{\"tasks\":[{\"id\":\"tc_a\"},{\"id\":\"tc_b\"}]}"));
        check(list is not null, "taskcenter vm list fixture");
        if (list is not null)
        {
            vm.AcceptList(list);
            check(vm.Listing == list, "taskcenter vm accepts list");
            check(vm.TaskIds.Count == 2 && vm.TaskIds[0] == "tc_a" && vm.TaskIds[1] == "tc_b", "taskcenter vm task ids from list");
            check(vm.TaskIdAt(0) == "tc_a" && vm.TaskIdAt(1) == "tc_b" && vm.TaskIdAt(2) == "", "taskcenter vm task id at");
            var next = TaskCenterViewParser.Listing(Resp("{\"tasks\":[{\"id\":\"tc_c\"}]}"));
            check(next is not null, "taskcenter vm next list fixture");
            if (next is not null)
            {
                vm.AcceptList(next);
                check(vm.Listing == next && vm.TaskIds.Count == 1 && vm.TaskIds[0] == "tc_c", "taskcenter vm accept list resets ids");
            }
        }

        var task = TaskCenterViewParser.Task(Resp("{\"id\":\"tc_a\"}"));
        check(task is not null, "taskcenter vm task fixture");
        if (task is not null)
        {
            vm.AcceptTask(task);
            check(vm.CurrentTask == task, "taskcenter vm accepts task");
        }
        check(Throws<ArgumentNullException>(() => vm.AcceptTask(null!)), "taskcenter vm rejects null task");
        check(Throws<ArgumentNullException>(() => vm.AcceptList(null!)), "taskcenter vm rejects null list");
        var logs = TaskCenterViewParser.Logs(Resp("{\"logs\":[]}"));
        check(logs is not null, "taskcenter vm logs fixture");
        if (logs is not null)
        {
            vm.AcceptLogs(logs);
            check(vm.CurrentLogs == logs, "taskcenter vm accepts logs");
        }
        check(Throws<ArgumentNullException>(() => vm.AcceptLogs(null!)), "taskcenter vm rejects null logs");
        var verify = TaskCenterViewParser.Verify(Resp("{\"ok\":true}"));
        check(verify is not null, "taskcenter vm verify fixture");
        if (verify is not null)
        {
            vm.AcceptVerify(verify);
            check(vm.Verification == verify, "taskcenter vm accepts verify");
        }
        check(Throws<ArgumentNullException>(() => vm.AcceptVerify(null!)), "taskcenter vm rejects null verify");

        vm.Clear();
        check(vm.TaskIds.Count == 0 && vm.CurrentTask is null && vm.Listing is null, "taskcenter vm clear resets state");
        check(vm.CurrentLogs is null && vm.Verification is null, "taskcenter vm clear resets logs verify");
    }

    private static void BoundaryShape(Action<bool, string> check)
    {
        check(TaskCenterViewParser.Task(ErrorResp()) is null, "taskcenter parser error envelope null");
        check(TaskCenterViewParser.Operation(ErrorResp()) is null, "taskcenter parser operation error envelope null");
        check(TaskCenterViewParser.Listing(ErrorResp()) is null, "taskcenter parser listing error envelope null");
        check(TaskCenterViewParser.Logs(ErrorResp()) is null, "taskcenter parser logs error envelope null");
        check(TaskCenterViewParser.Verify(ErrorResp()) is null, "taskcenter parser verify error envelope null");
        var nullResult = new CoreResponse(true, 0, null, null);
        check(TaskCenterViewParser.Task(nullResult) is null, "taskcenter parser null result null");
        check(TaskCenterViewParser.Operation(nullResult) is null, "taskcenter parser operation null result null");
        check(TaskCenterViewParser.Listing(nullResult) is null, "taskcenter parser listing null result null");
        check(TaskCenterViewParser.Logs(nullResult) is null, "taskcenter parser logs null result null");
        check(TaskCenterViewParser.Verify(nullResult) is null, "taskcenter parser verify null result null");
        check(TaskCenterViewParser.Task(Resp("[]")) is null, "taskcenter task non-object result null");
        check(TaskCenterViewParser.Operation(Resp("\"x\"")) is null, "taskcenter operation non-object result null");
        check(TaskCenterViewParser.Listing(Resp("[]")) is null, "taskcenter list non-object result null");
        check(TaskCenterViewParser.Logs(Resp("7")) is null, "taskcenter logs non-object result null");
        check(TaskCenterViewParser.Verify(Resp("null")) is null, "taskcenter verify non-object result null");
    }
}
