namespace NFStudio.App.Core.Domain.Orders;

/// <summary>UX P0-6：五段链每一步的展示状态（只读派生，不写回生产单）。</summary>
public enum OrderChainStepState
{
    Done,
    Current,
    Attention,
    Pending,
    Unknown,
}

public sealed record OrderChainStepView(
    string Key,
    int Order,
    string Title,
    OrderChainStepState State,
    string Glyph,
    string StatusLabel,
    string Summary,
    string AutomationName)
{
    public string Heading => (Order + 1) + " " + Title;
}

/// <summary>UX P0-6：输入 → 做法 → 运行 → 产物 → 交付的只读五段链（来自 typed OrderDetailView）。</summary>
public static class OrderChainPresentation
{
    public const int StepCount = 5;
    private const int Input = 0;
    private const int Recipe = 1;
    private const int Run = 2;
    private const int Output = 3;
    private const int Deliver = 4;

    public static IReadOnlyList<OrderChainStepView> Build(OrderDetailView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        var done = new[]
        {
            view.Inputs.Count > 0 && view.Inputs.All(input => !string.IsNullOrWhiteSpace(input.Digest)),
            view.Recipe is not null,
            false, // A run reference does not attest to successful completion.
            false,
            false, // Only a matching receipt can establish delivery.
        };
        var titles = new[] { "输入", "做法", "运行", "产物", "交付" };
        var summaries = new[]
        {
            view.Inputs.Count == 0 ? "尚未绑定输入" : "已绑定 " + view.Inputs.Count(input => !string.IsNullOrWhiteSpace(input.Digest)) + "/" + view.Inputs.Count,
            done[Recipe] ? "已锁定做法" : "尚未绑定做法",
            view.Runs.Count > 0 ? CoreUxText.Get("UxCode_Studio_HasRuns") : CoreUxText.Get("UxCode_Studio_NotRun"),
            view.Runs.Count > 0 ? CoreUxText.Get("UxCode_Studio_OutputUnknown") : CoreUxText.Get("UxCode_Studio_NoOutput"),
            CoreUxText.Get("UxCode_Studio_DeliveryUnknown"),
        };
        var current = CurrentStep(view, done);
        var nextLabel = OrderListPresentation.NextActionLabel(view.NextAction);
        var steps = new List<OrderChainStepView>(StepCount);
        for (var i = 0; i < StepCount; i++)
            steps.Add(Step(i, titles[i], summaries[i], done[i], i == current, view, nextLabel));
        return steps;
    }

    private static OrderChainStepView Step(
        int index, string title, string summary, bool done, bool isCurrent, OrderDetailView view, string nextLabel)
    {
        var error = isCurrent ? view.LastError : null;
        var state = error is not null ? OrderChainStepState.Attention
            : isCurrent ? OrderChainStepState.Current
            : index == Deliver || (view.Runs.Count > 0 && index is Run or Output) ? OrderChainStepState.Unknown
            : done ? OrderChainStepState.Done
            : OrderChainStepState.Pending;
        if (error is not null) summary = "上次失败：" + ErrorFix(error);
        else if (isCurrent && !done) summary = summary + " · 下一步：" + nextLabel;
        var (glyph, label) = state switch
        {
            OrderChainStepState.Done => ("✔", "已完成"),
            OrderChainStepState.Unknown => ("–", CoreUxText.Get("UxCode_Studio_Unknown")),
            OrderChainStepState.Current => ("▶", "当前"),
            OrderChainStepState.Attention => ("⚠", "需处理"),
            _ => ("○", "未开始"),
        };
        return new OrderChainStepView(Key(index), index, title, state, glyph, label, summary,
            "第 " + (index + 1) + " 步，共 " + StepCount + " 步：" + title + "，" + label + "，" + summary);
    }

    public static bool HasNextStep(OrderDetailView view) => view.State is OrderState.Draft or OrderState.Released && view.NextAction is not ("" or "none");

    public static string PrimaryActionText(OrderDetailView view) =>
        "继续：" + OrderListPresentation.NextActionLabel(view.NextAction);

    public static OrderChainStepView? FindCurrent(OrderDetailView view) =>
        Build(view).FirstOrDefault(step => step.State is OrderChainStepState.Current or OrderChainStepState.Attention);

    private static int CurrentStep(OrderDetailView view, bool[] done)
    {
        if (!HasNextStep(view)) return -1;
        var mapped = view.NextAction switch
        {
            "bind_inputs" or "fill_inputs" => Input,
            "bind_recipe" => Recipe,
            "run" => Run,
            "inspect_runs" => Output,
            "add_target" => Deliver,
            "release" => Run,
            _ => -1,
        };
        if (mapped >= 0) return mapped;
        for (var i = 0; i < StepCount; i++)
            if (!done[i]) return i;
        return -1;
    }

    private static string ErrorFix(OrderErrorView error) =>
        string.IsNullOrWhiteSpace(error.Fix)
            ? (string.IsNullOrWhiteSpace(error.Message) ? "请重试" : error.Message)
            : error.Fix;

    private static string Key(int index) => index switch
    {
        0 => "input",
        1 => "recipe",
        2 => "run",
        3 => "output",
        _ => "deliver",
    };
}
