using System.Text.Json.Nodes;

namespace NFStudio.App.Core;

/// <summary>工作台的 Agent 计划纯构造（不碰 UI/core）：内置单步计划与自动编排步骤。</summary>
public static class AgentPlanFactory
{
    /// <summary>内置单步只读计划（fulltext-search）。</summary>
    public static JsonObject BuiltinPlan(string goal, string mode, string docId, string docTitle, string text, string planId) =>
        new JsonObject
        {
            ["schema"] = "nf-agent-plan/1",
            ["id"] = planId,
            ["goal"] = goal,
            ["mode"] = mode,
            ["context"] = new JsonObject { ["selection"] = docId },
            ["steps"] = new JsonArray
            {
                new JsonObject
                {
                    ["id"] = "s001",
                    ["tool"] = "fulltext-search",
                    ["args"] = new JsonObject
                    {
                        ["documents"] = new JsonArray
                        {
                            new JsonObject { ["id"] = docId.Length == 0 ? "workbench" : docId, ["title"] = docTitle, ["text"] = text }
                        },
                        ["query"] = goal,
                        ["limit"] = 5
                    },
                    ["effect"] = "read",
                    ["risk"] = "R0",
                    ["reversible"] = true,
                    ["status"] = "pending"
                }
            },
            ["budget"] = new JsonObject { ["max_steps"] = 3, ["max_tokens"] = 2000, ["max_seconds"] = 30 },
            ["permissions"] = new JsonObject
            {
                ["profile"] = mode,
                ["scopes"] = new JsonArray { "draft", "project" }
            },
            ["status"] = "planned"
        };

    /// <summary>自动编排步骤：fulltext-search 恒在；goal 含「质量/检查/review」时加 quality-lite。</summary>
    public static JsonArray AutoPlanSteps(string goal, string docId, string docTitle, string text)
    {
        var docs = new JsonArray { new JsonObject { ["id"] = docId, ["title"] = docTitle, ["text"] = text } };
        var steps = new JsonArray
        {
            new JsonObject
            {
                ["id"] = "s001", ["tool"] = "fulltext-search",
                ["args"] = new JsonObject { ["documents"] = docs, ["query"] = goal, ["limit"] = 5 },
                ["effect"] = "read", ["risk"] = "R0", ["reversible"] = true, ["status"] = "pending"
            }
        };
        if (goal.Contains("质量") || goal.Contains("检查") || goal.Contains("review", StringComparison.OrdinalIgnoreCase))
        {
            steps.Add(new JsonObject
            {
                ["id"] = "s002", ["tool"] = "quality-lite",
                ["args"] = new JsonObject { ["text"] = text },
                ["effect"] = "read", ["risk"] = "R0", ["reversible"] = true, ["status"] = "pending"
            });
        }
        return steps;
    }
}
