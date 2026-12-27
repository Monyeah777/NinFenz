using System.Text.Json.Nodes;

namespace NFStudio.App.Core;

/// <summary>把命令组合编译成 nf-agent-plan/1；只生成计划，不执行。</summary>
public static class CommandPlanCompiler
{
    public static JsonObject Compile(IEnumerable<string> routes)
    {
        var steps = new JsonArray();
        var index = 0;
        foreach (var route in routes.Where(r => !string.IsNullOrWhiteSpace(r)).Take(20))
        {
            steps.Add(new JsonObject
            {
                ["id"] = "s" + index++,
                ["tool"] = "ui.navigate",
                ["args"] = new JsonObject { ["route"] = route },
                ["effect"] = "read",
                ["risk"] = "R0",
                ["reversible"] = true
            });
        }
        if (steps.Count == 0)
            steps.Add(new JsonObject { ["id"] = "s0", ["tool"] = "ui.navigate", ["args"] = new JsonObject { ["route"] = "library.home" }, ["effect"] = "read", ["risk"] = "R0", ["reversible"] = true });
        return new JsonObject
        {
            ["schema"] = "nf-agent-plan/1",
            ["id"] = "ap_command-compose",
            ["goal"] = CoreUxText.Get("UxCode_CoreB_CommandPlanCompiler_001"),
            ["mode"] = "co_pilot",
            ["steps"] = steps,
            ["budget"] = new JsonObject { ["max_steps"] = steps.Count, ["max_tokens"] = 1000, ["max_seconds"] = 60 },
            ["permissions"] = new JsonObject { ["profile"] = "co_pilot", ["scopes"] = new JsonArray("project") },
            ["status"] = "planned"
        };
    }
}
