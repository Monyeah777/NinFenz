namespace NFStudio.App.Core.Domain.Workbench;

/// <summary>A-02：旧 WorkbenchPlanText.StepLine 的 typed 等价（格式逐字一致）。</summary>
public static class WorkbenchDisplay
{
    public static string StepLine(WorkbenchPlanStepView step)
    {
        var id = step.Id ?? "?";
        var stage = step.Stage ?? "";
        var executor = step.Executor ?? "";
        var module = step.Module ?? "";
        return id + " · " + stage + " · " + executor + (module.Length == 0 ? "" : " · " + module);
    }
}
