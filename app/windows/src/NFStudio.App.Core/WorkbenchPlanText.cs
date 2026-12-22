using System.Text.Json.Nodes;

namespace NFStudio.App.Core;

/// <summary>工作台装配结果的纯文本/纯数据助手（从 WorkbenchPage 抽出，可单测）。</summary>
public static class WorkbenchPlanText
{
    /// <summary>PlanList 的一行：id · stage · executor [· module]（与 WorkbenchPage.RunAssemble 原格式一致）。</summary>
    public static string StepLine(JsonObject step)
    {
        var id = step["id"]?.GetValue<string>() ?? "?";
        var stage = step["stage"]?.GetValue<string>() ?? "";
        var executor = step["executor"]?.GetValue<string>() ?? "";
        var module = step["module"]?.GetValue<string>() ?? "";
        return $"{id} · {stage} · {executor}" + (string.IsNullOrEmpty(module) ? "" : $" · {module}");
    }

    /// <summary>装配输入 → asset provenance（只对已在 _assetProvenance 的槽位生成；labels 供状态行）。</summary>
    public static (JsonObject Provenance, List<string> Labels) ProvenanceFor(
        JsonObject assembleInputs, IReadOnlyDictionary<string, string> assetProvenance)
    {
        var prov = new JsonObject();
        var labels = new List<string>();
        foreach (var kv in assembleInputs)
        {
            if (!assetProvenance.TryGetValue(kv.Key, out var who)) continue;
            prov[kv.Key] = who;
            labels.Add(kv.Key + " ← " + who);
        }
        return (prov, labels);
    }
}
