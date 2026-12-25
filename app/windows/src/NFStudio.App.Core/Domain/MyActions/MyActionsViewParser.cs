using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.MyActions;

/// <summary>A-02：核心响应 -> 我的动作 typed view 的唯一边界；只读 JsonElement，不构造/改写业务 JSON。
/// 结果不是 JSON object 或不可解析时返回全默认 view（复刻旧空响应回退语义）；数组跳过非 object 杂项。</summary>
public static class MyActionsViewParser
{
    public static MyActionsListView List(CoreResponse response)
    {
        var root = MyActionsText.Root(response);
        if (root is null) return new MyActionsListView();
        var r = root.Value;
        var actions = new List<MyActionListItemView>();
        foreach (var el in MyActionsText.ObjectItems(r, "actions")) actions.Add(ParseListItem(el));
        var invalid = new List<MyActionInvalidView>();
        foreach (var el in MyActionsText.ObjectItems(r, "invalid")) invalid.Add(ParseInvalid(el));
        return new MyActionsListView
        {
            Actions = actions,
            Invalid = invalid,
            Count = MyActionsText.Text(r, "count"),
            Total = MyActionsText.Text(r, "total"),
            InvalidCount = MyActionsText.Text(r, "invalid_count"),
            ListDigest = MyActionsText.Text(r, "list_digest"),
        };
    }

    private static MyActionListItemView ParseListItem(JsonElement el) => new()
    {
        Id = MyActionsText.Text(el, "id"),
        Name = MyActionsText.Text(el, "name"),
        Version = MyActionsText.Text(el, "version"),
        StepCount = MyActionsText.Text(el, "step_count"),
        WriteStepCount = MyActionsText.Text(el, "write_step_count"),
        ParamCount = MyActionsText.Text(el, "param_count"),
        ActionDigest = MyActionsText.Text(el, "action_digest"),
    };

    private static MyActionInvalidView ParseInvalid(JsonElement el) => new()
    {
        Path = MyActionsText.Text(el, "path"),
        Code = MyActionsText.Text(el, "code"),
        Message = MyActionsText.Text(el, "message"),
    };

    private static MyActionIssueView ParseIssue(JsonElement el) => new()
    {
        Code = MyActionsText.Text(el, "code"),
        Path = MyActionsText.Text(el, "path"),
        Message = MyActionsText.Text(el, "message"),
    };

    public static MyActionsShowView Show(CoreResponse response)
    {
        var root = MyActionsText.Root(response);
        if (root is null) return new MyActionsShowView();
        var r = root.Value;
        var rec = MyActionsText.Object(r, "action");
        var p = MyActionsText.Object(r, "params");
        var view = new MyActionsShowView
        {
            HasAction = rec is not null,
            Version = MyActionsText.Text(r, "version"),
            Source = MyActionsText.Text(r, "source"),
            AllValid = MyActionsText.Text(r, "all_valid"),
            ShowDigest = MyActionsText.Text(r, "show_digest"),
            HasParams = p is not null,
            Steps = ParseShowSteps(r),
        };
        if (rec is { } action) ApplyShowAction(view, action);
        if (p is { } po) ApplyShowParams(view, po);
        return view;
    }

    private static void ApplyShowAction(MyActionsShowView view, JsonElement action)
    {
        view.ActionId = MyActionsText.Text(action, "id");
        view.ActionName = MyActionsText.Text(action, "name");
        view.ActionDescription = MyActionsText.Text(action, "description");
        view.ActionBy = MyActionsText.Text(action, "by");
        view.ActionCreatedAt = MyActionsText.Text(action, "created_at");
        view.ActionUpdatedAt = MyActionsText.Text(action, "updated_at");
        view.ActionSpecJson = BuildSpecJson(action);
    }

    private static void ApplyShowParams(MyActionsShowView view, JsonElement p)
    {
        view.ParamsProvidedJson = MyActionsText.RawOr(p, "provided", "{}");
        view.ParamsEffectiveJson = MyActionsText.RawOr(p, "effective", "{}");
        view.ParamsMissingJson = MyActionsText.RawOr(p, "missing", "[]");
        view.ParamsUnknownJson = MyActionsText.RawOr(p, "unknown", "[]");
        foreach (var el in MyActionsText.ObjectItems(p, "issues")) view.ParamIssues.Add(ParseIssue(el));
    }

    /// <summary>旧 RenderShow 的 SpecBox 回填：{name,description,params,steps} 四字段对象的紧凑 JSON 等价文本。</summary>
    private static string BuildSpecJson(JsonElement rec) =>
        "{\"name\":" + MyActionsText.RawOrNull(rec, "name") +
        ",\"description\":" + MyActionsText.RawOrNull(rec, "description") +
        ",\"params\":" + MyActionsText.RawOrNull(rec, "params") +
        ",\"steps\":" + MyActionsText.RawOrNull(rec, "steps") + "}";

    private static List<MyActionShowStepView> ParseShowSteps(JsonElement r)
    {
        var list = new List<MyActionShowStepView>();
        foreach (var el in MyActionsText.ObjectItems(r, "steps"))
        {
            list.Add(new MyActionShowStepView
            {
                Index = MyActionsText.Text(el, "index"),
                Id = MyActionsText.Text(el, "id"),
                Op = MyActionsText.Text(el, "op"),
                WriteText = MyActionsText.Text(el, "write"),
                Capability = MyActionsText.Text(el, "capability"),
                Valid = MyActionsText.Text(el, "valid"),
                Label = MyActionsText.Text(el, "label"),
                ArgsJson = MyActionsText.RawOr(el, "args", "{}"),
                EffectiveArgsJson = MyActionsText.RawOr(el, "effective_args", "{}"),
                EffectiveArgsDigest = MyActionsText.Text(el, "effective_args_digest"),
                HasUnresolved = MyActionsText.HasNonEmptyArray(el, "unresolved"),
                UnresolvedJson = MyActionsText.RawValue(el, "unresolved"),
                Issues = ParseIssues(el),
            });
        }
        return list;
    }

    private static List<MyActionIssueView> ParseIssues(JsonElement parent)
    {
        var list = new List<MyActionIssueView>();
        foreach (var el in MyActionsText.ObjectItems(parent, "issues")) list.Add(ParseIssue(el));
        return list;
    }

    public static MyActionsOperationView Operation(CoreResponse response)
    {
        var root = MyActionsText.Root(response);
        if (root is null) return new MyActionsOperationView();
        var r = root.Value;
        MyActionRecordView? record = null;
        if (MyActionsText.Object(r, "record") is { } rec) record = ParseRecord(rec);
        return new MyActionsOperationView
        {
            Action = MyActionsText.Text(r, "action"),
            ActionId = MyActionsText.Text(r, "action_id"),
            Name = MyActionsText.Text(r, "name"),
            Version = MyActionsText.Text(r, "version"),
            PreviousVersion = MyActionsText.Text(r, "previous_version"),
            Already = MyActionsText.Text(r, "already"),
            Changed = MyActionsText.Text(r, "changed"),
            ActionDigest = MyActionsText.Text(r, "action_digest"),
            ReceiptDigest = MyActionsText.Text(r, "receipt_digest"),
            ActionPath = MyActionsText.Text(r, "action_path"),
            HistoryJson = MyActionsText.RawOr(r, "history", "[]"),
            Record = record,
        };
    }

    private static MyActionRecordView ParseRecord(JsonElement rec)
    {
        var steps = new List<MyActionRecordStepView>();
        foreach (var el in MyActionsText.ObjectItems(rec, "steps"))
            steps.Add(new MyActionRecordStepView
            {
                Id = MyActionsText.Text(el, "id"),
                Op = MyActionsText.Text(el, "op"),
                ArgsJson = MyActionsText.RawOr(el, "args", "{}"),
            });
        return new MyActionRecordView
        {
            Name = MyActionsText.Text(rec, "name"),
            Description = MyActionsText.Text(rec, "description"),
            By = MyActionsText.Text(rec, "by"),
            CreatedAt = MyActionsText.Text(rec, "created_at"),
            UpdatedAt = MyActionsText.Text(rec, "updated_at"),
            Steps = steps,
        };
    }

    public static MyActionsRunView Run(CoreResponse response)
    {
        var root = MyActionsText.Root(response);
        if (root is null) return new MyActionsRunView();
        var r = root.Value;
        MyActionRunErrorView? error = null;
        if (MyActionsText.Object(r, "error") is { } err) error = ParseRunError(err);
        var steps = new List<MyActionRunStepView>();
        foreach (var el in MyActionsText.ObjectItems(r, "steps")) steps.Add(ParseRunStep(el));
        return new MyActionsRunView
        {
            Status = MyActionsText.Text(r, "status"),
            RunId = MyActionsText.Text(r, "run_id"),
            RunDigest = MyActionsText.Text(r, "run_digest"),
            ActionId = MyActionsText.Text(r, "action_id"),
            ActionVersion = MyActionsText.Text(r, "action_version"),
            ActionDigest = MyActionsText.Text(r, "action_digest"),
            CompletedStepsJson = MyActionsText.RawOr(r, "completed_steps", "[]"),
            PendingStepsJson = MyActionsText.RawOr(r, "pending_steps", "[]"),
            ApproveStepsJson = MyActionsText.RawOr(r, "approve_steps", "[]"),
            Error = error,
            Steps = steps,
        };
    }

    private static MyActionRunErrorView ParseRunError(JsonElement err) => new()
    {
        StepId = MyActionsText.Text(err, "step_id"),
        StepIndex = MyActionsText.Text(err, "step_index"),
        Op = MyActionsText.Text(err, "op"),
        Code = MyActionsText.Text(err, "code"),
        Message = MyActionsText.Text(err, "message"),
        Fix = MyActionsText.Text(err, "fix"),
    };

    private static MyActionRunStepView ParseRunStep(JsonElement el)
    {
        MyActionStepErrorView? error = null;
        if (MyActionsText.Object(el, "error") is { } se) error = ParseStepError(se);
        return new MyActionRunStepView
        {
            Index = MyActionsText.Text(el, "index"),
            Id = MyActionsText.Text(el, "id"),
            Op = MyActionsText.Text(el, "op"),
            WriteText = MyActionsText.Text(el, "write"),
            Status = MyActionsText.Text(el, "status"),
            EffectiveArgsDigest = MyActionsText.Text(el, "effective_args_digest"),
            ResultDigest = MyActionsText.Text(el, "result_digest"),
            Error = error,
        };
    }

    private static MyActionStepErrorView ParseStepError(JsonElement se) => new()
    {
        Code = MyActionsText.Text(se, "code"),
        Message = MyActionsText.Text(se, "message"),
        Fix = MyActionsText.Text(se, "fix"),
    };
}
