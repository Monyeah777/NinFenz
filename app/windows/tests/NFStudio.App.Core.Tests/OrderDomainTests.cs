using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02 属性/解析/迁移测试：纯领域对象，不依赖 core/UI。</summary>
internal static class OrderDomainTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            IdAndState(check);
            ParserHappyPath(check);
            ParserErrors(check);
            Transitions(check);
            NextActions(check);
            DetailMapping(check);
        }
        catch (Exception ex)
        {
            check(false, "OrderDomainTests crashed: " + ex.Message);
        }
    }

    private static void IdAndState(Action<bool, string> check)
    {
        check(OrderId.TryParse("po_test-0001", out var id) && id.Value == "po_test-0001", "order id valid");
        check(!OrderId.TryParse("po_a", out _), "order id too short rejected");
        check(!OrderId.TryParse("xx_abcd", out _), "order id wrong prefix rejected");
        check(!OrderId.TryParse("po_AB", out _), "order id uppercase rejected");
        check(!OrderId.TryParse("po_a/b", out _), "order id slash rejected");
        check(!OrderId.TryParse("", out _), "order id empty rejected");
        var threw = false;
        try { OrderId.Parse("bad"); } catch (OrderParseException ex) { threw = ex.Path == "$.id"; }
        check(threw, "OrderId.Parse throws located error");
        check(OrderStates.TryParse("draft", out var d) && d == OrderState.Draft && OrderStates.ToWire(d) == "draft", "state draft roundtrip");
        check(OrderStates.TryParse("archived", out var a) && OrderStates.ToWire(a) == "archived", "state archived roundtrip");
        check(!OrderStates.TryParse("revised", out _), "state unknown rejected");
    }

    private static void ParserHappyPath(Action<bool, string> check)
    {
        var order = OrderTestData.ValidOrder(tweak: o =>
        {
            o["inputs"] = new JsonArray { new JsonObject { ["slot"] = "s1", ["uri"] = "file:///a.md", ["digest"] = new string('a', 64), ["kind"] = "file" } };
            o["recipe"] = new JsonObject { ["id"] = "rc_1", ["version"] = "1.0.0", ["digest"] = new string('b', 64) };
            o["targets"] = new JsonArray { new JsonObject { ["form"] = "longform", ["format"] = "docx", ["profile"] = "default", ["required"] = true } };
            o["gates"] = new JsonArray { new JsonObject { ["id"] = "preflight", ["mode"] = "block" } };
            o["tags"] = new JsonArray { "t1" };
            o["last_error"] = new JsonObject { ["code"] = "NF-X-001", ["message"] = "坏了", ["fix"] = "修", ["at"] = "2026-12-24T01:00:00Z" };
            o["release_digest"] = new string('c', 64);
        });
        var view = OrderParser.Parse(order);
        check(view.Id.Value == "po_test-0001", "parse id");
        check(view.Title == "测试单", "parse title");
        check(view.State == OrderState.Draft, "parse state");
        check(view.Revision == 1, "parse revision");
        check(view.CreatedAt == "2026-12-24T00:00:00Z" && view.UpdatedAt == "2026-12-24T00:00:00Z", "parse timestamps");
        check(view.Inputs.Count == 1 && view.Inputs[0].Slot == "s1" && view.Inputs[0].Digest == new string('a', 64), "parse input");
        check(view.Recipe is not null && view.Recipe.Id == "rc_1" && view.Recipe.Version == "1.0.0", "parse recipe");
        check(view.Targets.Count == 1 && view.Targets[0].Required && view.Targets[0].Form == "longform", "parse target");
        check(view.Gates.Count == 1 && view.Gates[0].Id == "preflight" && view.Gates[0].Mode == "block", "parse gate");
        check(view.History.Count >= 1 && view.History[0].Action == "created", "parse history");
        check(view.Runs.Count == 0, "parse empty runs");
        check(view.LastError is not null && view.LastError.Code == "NF-X-001", "parse last_error");
        check(view.ReleaseDigest == new string('c', 64), "parse release digest");
        check(view.NextAction == "release", "next action ready to release");
        check(OrderParser.TryParse(order, out var parsed, out var error) && parsed is not null && error is null, "TryParse happy path");
        var reparsed = OrderParser.Parse(JsonNode.Parse(order.ToJsonString()) as JsonObject ?? throw new InvalidOperationException("roundtrip json"));
        check(reparsed.Id == view.Id && reparsed.Revision == view.Revision && reparsed.Title == view.Title && reparsed.NextAction == view.NextAction, "parse from JsonNode.Parse text roundtrip");
        var released = OrderTestData.View("released", o =>
        {
            o["inputs"] = new JsonArray { new JsonObject { ["slot"] = "s1", ["uri"] = null, ["digest"] = null, ["kind"] = "text" } };
            o["runs"] = new JsonArray { new JsonObject { ["run_id"] = "0123456789abcdef", ["revision"] = 1, ["run_dir"] = "runs/po_test-0001/run-1" } };
        });
        check(released.Runs.Count == 1 && released.Runs[0].RunDir == "runs/po_test-0001/run-1", "parse run_ref");
        check(released.NextAction == "inspect_runs", "released with runs next action");
    }

    private static void ParserErrors(Action<bool, string> check)
    {
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o.Remove("schema")), "$.schema", "missing schema");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["schema"] = "nf-other/1"), "$.schema", "wrong schema");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["id"] = "bad id"), "$.id", "bad id");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o.Remove("title")), "$.title", "missing title");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["title"] = ""), "$.title", "empty title");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["state"] = "bogus"), "$.state", "bad state");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["revision"] = 0), "$.revision", "revision below min");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["revision"] = "one"), "$.revision", "revision wrong type");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["inputs"] = new JsonObject()), "$.inputs", "inputs wrong type");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["inputs"] = new JsonArray { "x" }), "$.inputs[0]", "input item not object");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["inputs"] = new JsonArray { new JsonObject { ["uri"] = null, ["digest"] = null, ["kind"] = "text" } }), "$.inputs[0].slot", "input missing slot");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["targets"] = new JsonArray { new JsonObject { ["form"] = "f", ["format"] = "docx", ["profile"] = "p" } }), "$.targets[0].required", "target missing required");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["targets"] = new JsonArray { new JsonObject { ["form"] = "f", ["format"] = "docx", ["profile"] = "p", ["required"] = "yes" } }), "$.targets[0].required", "target required wrong type");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["history"] = new JsonArray()), "$.history", "empty history");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["history"] = new JsonArray { new JsonObject { ["at"] = "t", ["actor"] = "a", ["detail"] = "", ["revision"] = 1 } }), "$.history[0].action", "history missing action");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["runs"] = new JsonArray { new JsonObject { ["run_id"] = "0123456789abcdef", ["revision"] = 1 } }), "$.runs[0].run_dir", "run missing run_dir");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["recipe"] = new JsonObject { ["id"] = "rc", ["version"] = "1.0.0" }), "$.recipe.digest", "recipe missing digest");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["gates"] = new JsonArray { new JsonObject { ["mode"] = "block" } }), "$.gates[0].id", "gate missing id");
        ExpectError(check, OrderTestData.ValidOrder(tweak: o => o["last_error"] = "oops"), "$.last_error", "last_error wrong type");
        var bad = OrderTestData.ValidOrder(tweak: o => o["state"] = "bogus");
        var ok = OrderParser.TryParse(bad, out var view, out var error);
        check(!ok && view is null && error is not null && error.Path == "$.state" && error.Message.Contains("$.state", StringComparison.Ordinal), "TryParse returns located error");
    }

    private static void ExpectError(Action<bool, string> check, JsonObject order, string path, string label)
    {
        try
        {
            OrderParser.Parse(order);
            check(false, label + " accepted");
        }
        catch (OrderParseException ex)
        {
            check(ex.Path == path, label + " path expected " + path + " got " + ex.Path);
            check(ex.Message.Contains(path, StringComparison.Ordinal), label + " message carries path");
        }
    }

    private static void Transitions(Action<bool, string> check)
    {
        check(OrderTransitions.IsAllowed(OrderState.Draft, OrderAction.Release), "draft -> released allowed");
        check(!OrderTransitions.IsAllowed(OrderState.Released, OrderAction.Release), "released -> released rejected");
        check(OrderTransitions.IsAllowed(OrderState.Draft, OrderAction.Edit), "draft edit allowed");
        check(OrderTransitions.IsAllowed(OrderState.Draft, OrderAction.Archive), "draft archive allowed");
        check(OrderTransitions.IsAllowed(OrderState.Released, OrderAction.Revise), "released revise allowed");
        check(OrderTransitions.Apply(OrderState.Released, OrderAction.Revise) == OrderState.Draft, "revise returns draft");
        check(OrderTransitions.IsAllowed(OrderState.Released, OrderAction.Close), "released close allowed");
        check(OrderTransitions.Apply(OrderState.Released, OrderAction.Close) == OrderState.Closed, "close returns closed");
        check(OrderTransitions.IsAllowed(OrderState.Released, OrderAction.RecordRun), "released record run allowed");
        check(OrderTransitions.Apply(OrderState.Released, OrderAction.RecordRun) == OrderState.Released, "record run keeps state");
        check(OrderTransitions.IsAllowed(OrderState.Closed, OrderAction.Archive), "closed archive allowed");
        check(!OrderTransitions.IsAllowed(OrderState.Released, OrderAction.Archive), "released archive rejected");
        check(OrderTransitions.AllowedActions(OrderState.Draft).Count == 3, "draft action count");
        check(OrderTransitions.AllowedActions(OrderState.Archived).Count == 0, "archived is terminal");
        check(OrderTransitions.RequiresReason(OrderAction.Close), "close requires reason");
        check(!OrderTransitions.RequiresReason(OrderAction.Release), "release needs no reason flag");
        var threw = false;
        try { OrderTransitions.Apply(OrderState.Archived, OrderAction.Release); }
        catch (OrderTransitionException ex) { threw = ex.From == OrderState.Archived && ex.Action == OrderAction.Release; }
        check(threw, "illegal transition throws");
    }

    private static void NextActions(Action<bool, string> check)
    {
        check(OrderTestData.View("draft").NextAction == "bind_inputs", "next action bind_inputs");
        var missingDigest = OrderTestData.View("draft", o => o["inputs"] = new JsonArray { new JsonObject { ["slot"] = "s1", ["uri"] = null, ["digest"] = null, ["kind"] = "text" } });
        check(missingDigest.NextAction == "fill_inputs", "next action fill_inputs");
        var needRecipe = OrderTestData.View("draft", o => o["inputs"] = new JsonArray { new JsonObject { ["slot"] = "s1", ["uri"] = null, ["digest"] = new string('a', 64), ["kind"] = "text" } });
        check(needRecipe.NextAction == "bind_recipe", "next action bind_recipe");
        var needTarget = OrderTestData.View("draft", o =>
        {
            o["inputs"] = new JsonArray { new JsonObject { ["slot"] = "s1", ["uri"] = null, ["digest"] = new string('a', 64), ["kind"] = "text" } };
            o["recipe"] = new JsonObject { ["id"] = "rc", ["version"] = "1.0.0", ["digest"] = new string('b', 64) };
        });
        check(needTarget.NextAction == "add_target", "next action add_target");
        check(OrderTestData.View("released").NextAction == "run", "next action run");
        check(OrderTestData.View("closed").NextAction == "archive", "next action archive");
        check(OrderTestData.View("archived").NextAction == "none", "next action none");
    }

    private static void DetailMapping(Action<bool, string> check)
    {
        var releasedAt = "2026-12-24T02:00:00Z";
        var view = OrderTestData.View("released", o =>
        {
            o["release_digest"] = new string('d', 64);
            o["inputs"] = new JsonArray { new JsonObject { ["slot"] = "s1", ["uri"] = "file:///a.md", ["digest"] = new string('a', 64), ["kind"] = "file" } };
            o["runs"] = new JsonArray { new JsonObject { ["run_id"] = "0123456789abcdef", ["revision"] = 1, ["run_dir"] = "runs/po_test-0001/run-1" } };
            if (o["history"] is JsonArray history)
                history.Add(new JsonObject { ["at"] = releasedAt, ["actor"] = "alice", ["action"] = "released", ["detail"] = "revision 1", ["revision"] = 1 });
        });
        var detail = OrderDetailView.From(view, "/data/orders/po_test-0001.json");
        check(detail.State == OrderState.Released && detail.Title == "测试单", "detail state/title");
        check(detail.NextAction == "inspect_runs" && detail.Path.EndsWith("po_test-0001.json", StringComparison.Ordinal), "detail next action/path");
        check(detail.Steps.Count == 4 && detail.Steps[0].Status == OrderStepState.Done && detail.Steps[1].Status == OrderStepState.Current && detail.Steps[2].Status == OrderStepState.Pending, "detail lifecycle steps");
        check(detail.Evidence.Any(item => item.Kind == "history" && item.Label.Contains("released", StringComparison.Ordinal)), "detail history evidence");
        check(detail.Evidence.Any(item => item.Kind == "run" && item.Value.Contains("run-1", StringComparison.Ordinal)), "detail run evidence");
        check(detail.Evidence.Any(item => item.Kind == "input" && item.Label == "s1"), "detail input evidence");
        check(detail.Evidence.Any(item => item.Kind == "release" && item.Value == new string('d', 64)), "detail release evidence");
        var archived = OrderDetailView.From(OrderTestData.View("archived"), "x");
        check(archived.Steps[1].Status == OrderStepState.Skipped && archived.Steps[2].Status == OrderStepState.Skipped && archived.Steps[3].Status == OrderStepState.Current, "archived from draft skips release steps");
        var closed = OrderDetailView.From(OrderTestData.View("closed"), "x");
        check(closed.Steps[1].Status == OrderStepState.Done && closed.Steps[2].Status == OrderStepState.Current, "closed lifecycle steps");
    }
}

internal static class OrderTestData
{
    public static JsonObject ValidOrder(string state = "draft", Action<JsonObject>? tweak = null)
    {
        var order = new JsonObject
        {
            ["schema"] = "nf-production-order/1",
            ["id"] = "po_test-0001",
            ["revision"] = 1,
            ["title"] = "测试单",
            ["state"] = state,
            ["inputs"] = new JsonArray(),
            ["targets"] = new JsonArray(),
            ["runs"] = new JsonArray(),
            ["created_at"] = "2026-12-24T00:00:00Z",
            ["updated_at"] = "2026-12-24T00:00:00Z",
            ["history"] = new JsonArray
            {
                new JsonObject { ["at"] = "2026-12-24T00:00:00Z", ["actor"] = "user", ["action"] = "created", ["detail"] = "", ["revision"] = 1 },
            },
        };
        order["recipe"] = null;
        order["release_digest"] = null;
        tweak?.Invoke(order);
        return order;
    }

    public static OrderView View(string state, Action<JsonObject>? tweak = null) =>
        OrderParser.Parse(ValidOrder(state, tweak));
}
