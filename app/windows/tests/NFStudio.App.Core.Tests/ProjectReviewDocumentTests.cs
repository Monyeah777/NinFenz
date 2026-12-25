using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Tests;

/// <summary>A-04：ProjectEditor 评审写回文档形态的纯函数单测（BuildReviewed 从 Review 拆出）。</summary>
internal static class ProjectReviewDocumentTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            var raw = new JsonObject
            {
                ["status"] = "authoring",
                ["history"] = new JsonArray(new JsonObject { ["op"] = "import", ["digest"] = "old" })
            };
            var updated = ProjectEditor.BuildReviewed(raw, true, "Alice", "looks good", new string('a', 64));
            check((string?)updated["status"] == "reviewed", "review approve sets reviewed");
            check((string?)updated["review"]?["state"] == "approved", "review approve state");
            check((string?)updated["review"]?["reviewer"] == "Alice" && (string?)updated["review"]?["note"] == "looks good",
                "review keeps reviewer and note");
            check((string?)updated["review"]?["subject_digest"] == new string('a', 64), "review binds subject digest");
            var history = updated["history"] as JsonArray;
            check(history is { Count: 2 } && (string?)history[0]?["op"] == "import", "review appends history keeping prior entry");
            check((string?)history?[1]?["op"] == "review" && (string?)history?[1]?["digest"] == new string('a', 64),
                "review history records review digest");
            check(DateTimeOffset.TryParse((string?)history?[1]?["at"], out _), "review history timestamp is ISO");
            check((string?)raw["status"] == "authoring" && (raw["history"] as JsonArray)?.Count == 1 && raw["review"] is null,
                "review leaves raw document untouched");

            var rejectedRaw = new JsonObject { ["status"] = "draft" };
            var rejected = ProjectEditor.BuildReviewed(rejectedRaw, false, "Bob", "needs work", new string('b', 64));
            check((string?)rejected["status"] == "draft", "review reject keeps prior status");
            check((string?)rejected["review"]?["state"] == "rejected" && (string?)rejected["review"]?["reviewer"] == "Bob",
                "review reject state");
            check((rejected["history"] as JsonArray) is { Count: 1 }, "review reject seeds history");

            var bare = ProjectEditor.BuildReviewed(new JsonObject(), false, "Bob", "no status", new string('c', 64));
            check((string?)bare["status"] == "authoring", "review missing status defaults to authoring");
        }
        catch (Exception ex)
        {
            check(false, "ProjectReviewDocumentTests crashed: " + ex.Message);
        }
    }
}
