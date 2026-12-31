using System.Text.Json;
using NFStudio.App.Core.Domain.Orders;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

internal static class ProductionContinuityTests
{
    public static void Run(Action<bool, string> check)
    {
        var row = new OrderRowView(OrderId.Parse("po_demo"), "Demo", OrderState.Released, 1, "run", "", "", "");
        var card = OrderListPresentation.Card(row, DateTimeOffset.UtcNow);
        check(card.Status == OrderListStatus.Ready && card.StatusLabel == "待运行", "released without a run waits");
        var moment = new DateTimeOffset(2026, 12, 31, 8, 30, 0, TimeSpan.FromHours(8));
        var dated = row with { UpdatedAt = moment.ToString("O") };
        var older = dated with { UpdatedAt = "2026-12-30T00:30:00Z" };
        check(OrderListPresentation.Card(dated, moment).UpdatedAtValue == moment.ToUniversalTime()
            && OrderListPresentation.Card(older, moment).UpdatedAtValue == moment.AddDays(-1)
            && card.UpdatedAtValue == DateTimeOffset.MinValue, "copying a row refreshes its timestamp without mutating earlier sort keys");
        var malformed = OrderListPresentation.Card(older with { UpdatedAt = "not-a-time" }, moment);
        check(malformed.UpdatedAtValue == DateTimeOffset.MinValue && malformed.UpdatedText == "not-a-time",
            "unparseable dates retain their wire value and sort at the minimum");
        var empty = OrderTestData.View("draft", _ => { }) with { State = OrderState.Archived };
        var detail = OrderDetailView.From(empty, "draft");
        check(OrderChainPresentation.FindCurrent(detail) is null &&
            OrderChainPresentation.Build(detail)[4].State == OrderChainStepState.Unknown, "no action or receipt inferred from archive");
        var entry = new AdeRollbackEntry("block", "old", "b", null, null, "");
        check(!entry.Matches("new"), "unversioned rollback needs manual review");
        var bound = entry.Bind("doc-A", "new");
        check(bound.DocumentId == "doc-A" && bound.Matches("new") && !bound.Matches("other"), "rollback targets original post-image");

        var approvals = new List<bool>();
        using var client = CoreNative.CreateForTest(request =>
        {
            using var doc = JsonDocument.Parse(request);
            var op = doc.RootElement.GetProperty("op").GetString();
            if (op == "assemble-resume")
                approvals.Add(doc.RootElement.GetProperty("in").GetProperty("confirm_gate").GetBoolean());
            if (op == "export") throw new InvalidOperationException("Stale output reached export");
            return """{"ok":true,"exit":0,"result":{"markdown":"Alpha","plan":{"id":"p"}}}""";
        });
        var svc = new ProductionService(client);
        var wb = new ProductionWorkbench(svc) { Title = "A" };
        wb.SetText("Alpha");
        check(wb.Build() && wb.Markdown == "Alpha" && wb.LastPlan is not null, "successful build publishes output");
        wb.SetText("Beta");
        check(wb.CurrentOutput is null && wb.LastPlan is null && wb.PreviousOutput?.Title == "A", "edit invalidates result and plan only");
        wb.Title = "B";
        wb.SetText("");
        check(!wb.Build() && wb.ErrorCode == "NF-E-003" && wb.Error?.StartsWith("正文为空") == true, "action comes before diagnostic");
        check(!wb.Export("unused") && wb.PreviousOutput?.Markdown == "Alpha", "failed build cannot export previous output");
        check(!new DeliveryService(svc).Create("empty", "body", "unused", Array.Empty<string>()).Ok, "no empty delivery");
        svc.ResumeAssemble("unused", false);
        svc.ResumeAssemble("unused", true);
        check(approvals.SequenceEqual(new[] { false, true }), "resume and approval are distinct");
        CheckCheckpoint(check);
    }

    private static void CheckCheckpoint(Action<bool, string> check)
    {
        var folder = Path.Combine(AppContext.BaseDirectory, "nf-review-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        var state = Path.Combine(folder, "run.json");
        var plan = Path.Combine(folder, "plan.json");
        File.WriteAllText(state, """{"status":"awaiting_gate","next":"S1","run_id":"r","plan_digest":"p"}""");
        File.WriteAllText(plan, "{}");
        var review = CheckpointReview.Read(folder);
        check(review is { Step: "S1" } && review.IsCurrent(folder), "pending checkpoint matches");
        File.AppendAllText(plan, " ");
        check(review is not null && !review.IsCurrent(folder), "plan changed while dialog open");
    }
}
