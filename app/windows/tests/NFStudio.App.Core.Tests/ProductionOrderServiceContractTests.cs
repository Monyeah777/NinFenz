using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>coverage-gaps：ProductionOrderService 对依赖契约漂移、核心失败、CAS 竞态与换锁请求字段的真实行为测试。
/// 走产品既有的 CoreClient.CreateForTest 托管 invoker（同一 Call/CoreResponse.Parse 路径），磁盘用临时 home。</summary>
internal static class ProductionOrderServiceContractTests
{
    private static JsonObject Obj(string json) => JsonNode.Parse(json)!.AsObject();

    private static string Env(JsonObject? result = null, bool ok = true, int exit = 0, JsonObject? error = null)
    {
        var root = new JsonObject { ["ok"] = ok, ["exit"] = exit };
        if (result is not null) root["result"] = result;
        if (error is not null) root["error"] = error;
        return root.ToJsonString();
    }

    private static JsonObject Error(string code, string message = "synthetic error", string fix = "fix it", int exit = 1) =>
        new() { ["code"] = code, ["message"] = message, ["fix"] = fix, ["exit"] = exit };

    private static string Op(string request) { using var doc = JsonDocument.Parse(request); return doc.RootElement.GetProperty("op").GetString() ?? ""; }

    private static string IdFromOrderCheck(string request)
    {
        using var doc = JsonDocument.Parse(request);
        var order = doc.RootElement.GetProperty("in").GetProperty("order");
        return order.TryGetProperty("id", out var id) ? id.GetString() ?? "" : "";
    }

    private static JsonObject Summary(string id, string title = "Checked", string state = "draft", long revision = 2, JsonNode? latestRun = null)
    {
        return new JsonObject
        {
            ["id"] = id, ["title"] = title, ["state"] = state, ["revision"] = revision,
            ["next_action"] = "bind_inputs", ["updated_at"] = "2026-12-27T00:00:00Z",
            ["latest_run"] = latestRun ?? new JsonObject { ["run_id"] = "run-" + id },
        };
    }

    private static string CheckOk(string id, string title = "Checked", string state = "draft", JsonNode? latestRun = null)
    {
        return Env(new JsonObject
        {
            ["valid"] = true, ["summary"] = Summary(id, title, state, 2, latestRun),
            ["canonical_digest"] = new string('c', 64), ["latest_run"] = "run-" + id,
        });
    }

    public static void Run(Action<bool, string> check)
    {
        try { ListProtocolDrift(check); } catch (Exception ex) { check(false, "order.contract list crashed: " + ex.Message); }
        try { ListIndividuallyProtocol(check); } catch (Exception ex) { check(false, "order.contract list-fallback crashed: " + ex.Message); }
        try { ReadDetailBoundaries(check); } catch (Exception ex) { check(false, "order.contract read crashed: " + ex.Message); }
        try { CreateDraftCoreFailures(check); } catch (Exception ex) { check(false, "order.contract create crashed: " + ex.Message); }
        try { GoalProposalCreateCoreFailures(check); } catch (Exception ex) { check(false, "order.contract goal crashed: " + ex.Message); }
        try { ParamsCoreFailuresAndRace(check); } catch (Exception ex) { check(false, "order.contract params crashed: " + ex.Message); }
        try { LockChangeFakeCore(check); } catch (Exception ex) { check(false, "order.contract lock-change crashed: " + ex.Message); }
    }

    // order-list 是核心派生值的加速路径；核心报错或返回了与文件数/文件名不一致的信封时，必须退回逐文件 order-check，不能丢行/丢问题。
    private static void ListProtocolDrift(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("order-contract-list");
        try
        {
            var ordersDir = Path.Combine(home, "orders");
            foreach (var id in new[] { "po_a", "po_b", "po_c" })
                CoreTestSupport.WriteJson(Path.Combine(ordersDir, id + ".json"), new JsonObject { ["schema"] = "nf-production-order/1", ["id"] = id });
            Func<string, string?>? handler = null;
            using var client = CoreNative.CreateForTest(request => handler!(request));
            var svc = new ProductionOrderService(client, home);
            var ops = new List<string>();
            string listResponse = "";
            handler = request =>
            {
                var op = Op(request);
                ops.Add(op);
                if (op == "order-list") return listResponse;
                if (op == "order-check") return CheckOk(IdFromOrderCheck(request));
                return Env(ok: false, exit: 1, error: Error("NF-TEST-UNEXPECTED", op));
            };

            var cases = new (string Name, string Response)[]
            {
                ("order-list error envelope", Env(ok: false, exit: 1, error: Error("NF-LIST-1"))),
                ("order-list ok without result", Env()),
                ("order-list empty result object", Env(new JsonObject())),
                ("order-list orders not array", Env(Obj("{\"orders\":{},\"invalid\":[]}"))),
                ("order-list invalid not array", Env(Obj("{\"orders\":[],\"invalid\":null}"))),
                ("order-list count mismatch", Env(Obj("{\"orders\":[{\"file\":\"po_a.json\",\"id\":\"po_a\"}],\"invalid\":[]}"))),
                ("order-list non-object order entry", Env(Obj("{\"orders\":[\"oops\",{\"file\":\"po_b.json\",\"id\":\"po_b\"}],\"invalid\":[]}"))),
                ("order-list duplicate file entry", Env(Obj("{\"orders\":[{\"file\":\"po_a.json\",\"id\":\"po_a\"},{\"file\":\"po_a.json\",\"id\":\"po_a\"}],\"invalid\":[]}"))),
                ("order-list non-object invalid entry", Env(Obj("{\"orders\":[{\"file\":\"po_a.json\",\"id\":\"po_a\"}],\"invalid\":[7]}"))),
                ("order-list invalid entry reuses an order file", Env(Obj("{\"orders\":[{\"file\":\"po_a.json\",\"id\":\"po_a\"}],\"invalid\":[{\"file\":\"po_a.json\",\"error\":{\"message\":\"bad\"}}]}"))),
            };
            foreach (var (name, response) in cases)
            {
                listResponse = response;
                ops.Clear();
                var result = svc.List();
                check(result.Items.Count == 3 && result.Items.All(i => i.Title == "Checked") && result.Invalid.Count == 0,
                    "order.contract " + name + " falls back to per-file order-check without losing rows");
                check(ops.Count(o => o == "order-list") == 1 && ops.Count(o => o == "order-check") == 3,
                    "order.contract " + name + " retried every file exactly once");
            }

            // 合法快速路径：对象/字符串 latest_run、非字符串 title 与非数字 revision 的旧语义（空串/0）不能抛。
            listResponse = Env(Obj("{\"orders\":[" +
                "{\"file\":\"po_a.json\",\"id\":\"po_alpha\",\"title\":\"Alpha\",\"state\":\"draft\",\"revision\":3,\"next_action\":\"bind_inputs\",\"updated_at\":\"t1\",\"latest_run\":{\"run_id\":\"run-1\"}}," +
                "{\"file\":\"po_b.json\",\"id\":\"po_beta\",\"title\":7,\"state\":\"bogus\",\"revision\":\"three\",\"next_action\":\"x\",\"updated_at\":\"t2\",\"latest_run\":\"run-b\"}]," +
                "\"invalid\":[{\"file\":\"po_c.json\",\"error\":{\"message\":\"broken\"}}]}"));
            ops.Clear();
            var fast = svc.List();
            check(ops.Count(o => o == "order-check") == 0 && ops.Count(o => o == "order-list") == 1, "order.contract valid order-list stays on the fast path");
            check(fast.Items.Count == 2 && fast.Invalid.Count == 1 && fast.Invalid[0].File == "po_c.json" && fast.Invalid[0].Message == "broken", "order.contract fast-path rows/invalid mapped");
            check(fast.Items[0].Title == "Alpha" && fast.Items[0].Revision == 3 && fast.Items[0].LatestRun == "run-1", "order.contract fast-path object latest_run and numeric fields");
            check(fast.Items[1].Title == "" && fast.Items[1].Revision == 0 && fast.Items[1].LatestRun == "run-b", "order.contract fast-path non-string/non-number fields degrade to empty/0");
            var typed = svc.ListOrders();
            check(typed.Orders.Count == 1 && typed.Orders[0].Id.Value == "po_alpha", "order.contract ListOrders keeps map-able rows");
            check(typed.Invalid.Count == 2 && typed.Invalid.Any(i => i.File == "po_b.json" && i.Message.Contains("bogus")), "order.contract ListOrders maps bad state to invalid instead of throwing");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    // 回退路径里每个文件都可能由核心报错、判不合法但没有 issues、或缺少 summary；必须一文件一行并继续后面的文件。
    private static void ListIndividuallyProtocol(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("order-contract-fallback");
        try
        {
            var ordersDir = Path.Combine(home, "orders");
            var ids = new[] { "po_errok", "po_errno", "po_issue", "po_noissues", "po_nosummary", "po_types", "po_strrun" };
            foreach (var id in ids)
                CoreTestSupport.WriteJson(Path.Combine(ordersDir, id + ".json"), new JsonObject { ["schema"] = "nf-production-order/1", ["id"] = id });
            Func<string, string?>? handler = null;
            using var client = CoreNative.CreateForTest(request => handler!(request));
            handler = request =>
            {
                var op = Op(request);
                if (op == "order-list") return Env(ok: false, exit: 1, error: Error("NF-LIST-2"));
                if (op != "order-check") return Env(ok: false, exit: 1, error: Error("NF-TEST-UNEXPECTED", op));
                var id = IdFromOrderCheck(request);
                return id switch
                {
                    "po_errok" => Env(ok: false, exit: 1, error: Error("NF-CHECK-1", "synthetic core error")),
                    "po_errno" => Env(ok: false, exit: 1),
                    "po_issue" => Env(new JsonObject { ["valid"] = false, ["issues"] = new JsonArray(new JsonObject { ["code"] = "X", ["message"] = "bad field" }) }),
                    "po_noissues" => Env(new JsonObject { ["valid"] = false, ["issues"] = new JsonArray() }),
                    "po_nosummary" => Env(new JsonObject { ["valid"] = true }),
                    "po_types" => Env(new JsonObject
                    {
                        ["valid"] = true,
                        ["summary"] = new JsonObject
                        {
                            ["id"] = "po_types", ["title"] = 7, ["state"] = "draft", ["revision"] = "not-a-number",
                            ["next_action"] = "x", ["updated_at"] = "t", ["latest_run"] = new JsonObject { ["run_id"] = 42 },
                        },
                    }),
                    "po_strrun" => Env(new JsonObject
                    {
                        ["valid"] = true,
                        ["summary"] = new JsonObject
                        {
                            ["id"] = "po_strrun", ["title"] = "Typed", ["state"] = "draft", ["revision"] = 4,
                            ["next_action"] = "x", ["updated_at"] = "t", ["latest_run"] = "r-str",
                        },
                    }),
                    _ => Env(ok: false, exit: 1, error: Error("NF-CHECK-UNKNOWN", id)),
                };
            };
            var svc = new ProductionOrderService(client, home);
            var list = svc.List();
            check(list.Items.Count == 2 && list.Invalid.Count == 5, "order.contract fallback partitions 7 files into valid/invalid");
            check(list.Invalid.Any(i => i.File == "po_errok.json" && i.Message == "synthetic core error"), "order.contract fallback keeps core error message");
            check(list.Invalid.Any(i => i.File == "po_errno.json" && i.Message.Length > 0), "order.contract fallback supplies local message when core error object is absent");
            check(list.Invalid.Any(i => i.File == "po_issue.json" && i.Message == "bad field"), "order.contract fallback reports first invariant issue");
            check(list.Invalid.Any(i => i.File == "po_noissues.json" && i.Message == ""), "order.contract fallback handles invalid verdict without issues");
            check(list.Invalid.Any(i => i.File == "po_nosummary.json" && i.Message.Length > 0), "order.contract fallback reports valid verdict without summary");
            var typedRow = list.Items.FirstOrDefault(i => i.Id == "po_types");
            check(typedRow is not null && typedRow.Title == "" && typedRow.Revision == 0 && typedRow.LatestRun == "", "order.contract fallback wrong scalar kinds degrade to empty/0");
            var strRun = list.Items.FirstOrDefault(i => i.Id == "po_strrun");
            check(strRun is not null && strRun.Revision == 4 && strRun.LatestRun == "r-str", "order.contract fallback accepts string latest_run");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    // Read / ReadOrderDetail：核心判 valid=true 后仍要有 summary/canonical 文本；node 文本对非字符串保留 JSON 原文。
    private static void ReadDetailBoundaries(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("order-contract-read");
        try
        {
            var ordersDir = Path.Combine(home, "orders");
            var path = Path.Combine(ordersDir, "po_read.json");
            CoreTestSupport.WriteJson(path, OrderTestData.ValidOrder("draft"));
            Func<string, string?>? handler = null;
            using var client = CoreNative.CreateForTest(request => handler!(request));
            var svc = new ProductionOrderService(client, home);
            string checkResponse = "";
            handler = request => Op(request) == "order-check" ? checkResponse : Env(ok: false, exit: 1, error: Error("NF-TEST-UNEXPECTED", Op(request)));

            checkResponse = Env(new JsonObject
            {
                ["valid"] = true, ["canonical_digest"] = 123, ["latest_run"] = new JsonObject { ["run_id"] = "r1" },
            });
            var detail = svc.ReadOrderDetail(path);
            check(detail.Ok && detail.View is not null && detail.View.CanonicalDigest == "123" && detail.View.LatestRunText == "{\"run_id\":\"r1\"}",
                "order.contract ReadOrderDetail preserves non-string canonical/latest_run as JSON text");
            var readAgain = svc.Read(path);
            check(readAgain.Ok && readAgain.Result?["order"]?["id"] is not null, "order.contract Read can reuse the same core response without JsonNode parent conflicts");

            checkResponse = Env(new JsonObject { ["valid"] = true, ["canonical_digest"] = null, ["latest_run"] = null });
            var nulls = svc.ReadOrderDetail(path);
            check(nulls.Ok && nulls.View is not null && nulls.View.CanonicalDigest == "" && nulls.View.LatestRunText == "", "order.contract ReadOrderDetail null digests render empty");

            checkResponse = Env(ok: false, exit: 2, error: Error("NF-READ-FAKE", "read failed", "fix read", 2));
            var readErr = svc.Read(path);
            check(!readErr.Ok && readErr.Error?.Code == "NF-READ-FAKE" && readErr.Exit == 2, "order.contract Read propagates core failure envelope");
            var detailErr = svc.ReadOrderDetail(path);
            check(!detailErr.Ok && detailErr.Error?.Code == "NF-READ-FAKE" && detailErr.Error.Message == "read failed", "order.contract ReadOrderDetail maps core failure to typed failure");

            checkResponse = Env(new JsonObject { ["valid"] = false, ["issues"] = new JsonArray(new JsonObject { ["message"] = "invariant broke" }) });
            var invalid = svc.Read(path);
            check(!invalid.Ok && invalid.Error?.Code == "NF-ORD-007" && invalid.Error.Message.Contains("invariant broke"), "order.contract Read surfaces first invariant issue");

            // 核心谎报 valid=true、但文档不是合法订单：Read 原样返回，typed 详情必须给带路径的失败而不是抛异常。
            var badPath = Path.Combine(ordersDir, "po_bad_order.json");
            CoreTestSupport.WriteJson(badPath, Obj("{\"schema\":\"nf-production-order/1\"}"));
            checkResponse = Env(new JsonObject { ["valid"] = true, ["canonical_digest"] = "dig", ["latest_run"] = "" });
            var badRead = svc.Read(badPath);
            check(badRead.Ok, "order.contract Read trusts core valid verdict");
            var badDetail = svc.ReadOrderDetail(badPath);
            check(!badDetail.Ok && badDetail.View is null && badDetail.Error?.Code == "NF-ORD-007" && badDetail.Error.Fix.Contains("$."),
                "order.contract ReadOrderDetail turns parser exception into typed failure with JSON path");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    // CreateDraft：order-new / canonical 的核心失败与缺失/空结果不得落半成品；成功时只把 canonical 文本写到最终文件。
    private static void CreateDraftCoreFailures(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("order-contract-create");
        try
        {
            var ordersDir = Path.Combine(home, "orders");
            var validDoc = OrderTestData.ValidOrder("draft");
            Func<string, string?>? handler = null;
            using var client = CoreNative.CreateForTest(request => handler!(request));
            var svc = new ProductionOrderService(client, home);
            string orderNew = "";
            string canonical = "";
            handler = request => Op(request) switch
            {
                "order-new" => orderNew,
                "canonical" => canonical,
                _ => Env(ok: false, exit: 1, error: Error("NF-TEST-UNEXPECTED", Op(request))),
            };

            orderNew = Env(ok: false, exit: 1, error: Error("NF-NEW-FAKE", "cannot create", "fix new", 1));
            var newErr = svc.CreateDraft("Fake", "longform");
            check(!newErr.Ok && newErr.Error?.Code == "NF-NEW-FAKE", "order.contract CreateDraft propagates order-new failure");
            orderNew = Env(new JsonObject { ["canonical_digest"] = new string('a', 64) });
            var noOrder = svc.CreateDraft("Fake", "longform");
            check(!noOrder.Ok && noOrder.Error?.Code == "NF-E-002" && noOrder.Exit == 4, "order.contract CreateDraft rejects order-new result without order object");
            check(Directory.GetFiles(ordersDir, "*.json").Length == 0, "order.contract CreateDraft writes nothing before canonical text exists");

            orderNew = Env(new JsonObject { ["order"] = validDoc.DeepClone() });
            canonical = Env(ok: false, exit: 2, error: Error("NF-CANON-FAKE", "canonical failed", "fix canon", 2));
            var canonErr = svc.CreateDraft("Fake", "longform");
            check(!canonErr.Ok && canonErr.Error?.Code == "NF-CANON-FAKE" && canonErr.Exit == 2, "order.contract CreateDraft propagates canonical failure");
            canonical = Env(new JsonObject { ["canonical"] = "" });
            var emptyCanon = svc.CreateDraft("Fake", "longform");
            check(!emptyCanon.Ok && emptyCanon.Error?.Code == "NF-E-002" && emptyCanon.Exit == 4, "order.contract CreateDraft rejects empty canonical text");
            canonical = Env(new JsonObject { ["canonical"] = 123 });
            var nonStringCanon = svc.CreateDraft("Fake", "longform");
            check(!nonStringCanon.Ok && nonStringCanon.Error?.Code == "NF-E-002", "order.contract CreateDraft rejects non-string canonical text");
            check(Directory.GetFiles(ordersDir, "*.json").Length == 0 && Directory.GetFiles(ordersDir, ".nf-order-*.tmp").Length == 0,
                "order.contract CreateDraft failures leave no order/temp files");

            canonical = Env(new JsonObject { ["canonical"] = "{\"from\":\"fake-canonical\"}" });
            var made = svc.CreateDraft("Fake", " longform ");
            var madePath = made.Result?["path"]?.GetValue<string>() ?? "";
            check(made.Ok && madePath.Length > 0 && File.Exists(madePath), "order.contract CreateDraft writes canonical text from core");
            check(File.ReadAllText(madePath) == "{\"from\":\"fake-canonical\"}", "order.contract CreateDraft file bytes are canonical text");
            check(made.Result?["order"] is JsonObject && made.Result?["path"]?.GetValue<string>() == madePath, "order.contract CreateDraft folds original order-new result with path");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    // GoalProposalCreate：确认过的 proposal 建单同样要跑 canonical 与原子写；核心失败不能产生 draft。
    private static void GoalProposalCreateCoreFailures(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("order-contract-goal");
        try
        {
            var ordersDir = Path.Combine(home, "orders");
            var validDoc = OrderTestData.ValidOrder("draft");
            Func<string, string?>? handler = null;
            using var client = CoreNative.CreateForTest(request => handler!(request));
            var svc = new ProductionOrderService(client, home);
            string madeResponse = "";
            string canonical = "";
            string lastRequest = "";
            handler = request =>
            {
                var op = Op(request);
                if (op == "order-from-proposal") { lastRequest = request; return madeResponse; }
                if (op == "canonical") return canonical;
                return Env(ok: false, exit: 1, error: Error("NF-TEST-UNEXPECTED", op));
            };
            var proposal = Obj("{\"schema\":\"nf-order-proposal/1\",\"proposal_digest\":\"p\"}");

            madeResponse = Env(ok: false, exit: 1, error: Error("NF-GOAL-FAKE", "goal failed", "fix goal", 1));
            var failed = svc.GoalProposalCreate(proposal);
            check(!failed.Ok && failed.Error?.Code == "NF-GOAL-FAKE", "order.contract GoalProposalCreate propagates order-from-proposal failure");
            madeResponse = Env(new JsonObject { ["proposal_digest"] = "p" });
            var noOrder = svc.GoalProposalCreate(proposal);
            check(!noOrder.Ok && noOrder.Error?.Code == "NF-GOAL-007" && noOrder.Exit == 4, "order.contract GoalProposalCreate rejects result without order");

            madeResponse = Env(new JsonObject { ["order"] = validDoc.DeepClone() });
            canonical = Env(ok: false, exit: 2, error: Error("NF-CANON-FAKE", "canonical failed", "fix canon", 2));
            var canonErr = svc.GoalProposalCreate(proposal);
            check(!canonErr.Ok && canonErr.Error?.Code == "NF-CANON-FAKE", "order.contract GoalProposalCreate propagates canonical failure");
            canonical = Env(new JsonObject { ["canonical"] = "" });
            var empty = svc.GoalProposalCreate(proposal);
            check(!empty.Ok && empty.Error?.Code == "NF-E-002" && empty.Exit == 4, "order.contract GoalProposalCreate rejects empty canonical text");
            check(!Directory.Exists(ordersDir) || Directory.GetFiles(ordersDir, "*.json").Length == 0, "order.contract GoalProposalCreate failures write no drafts");

            canonical = Env(new JsonObject { ["canonical"] = "{\"from\":\"goal-canonical\"}" });
            var made = svc.GoalProposalCreate(proposal, "  Goal title  ");
            var madePath = made.Result?["path"]?.GetValue<string>() ?? "";
            check(made.Ok && madePath.Length > 0 && File.Exists(madePath), "order.contract GoalProposalCreate writes canonical draft");
            check(File.ReadAllText(madePath) == "{\"from\":\"goal-canonical\"}", "order.contract GoalProposalCreate file bytes are canonical text");
            using (var doc = JsonDocument.Parse(lastRequest))
            {
                var input = doc.RootElement.GetProperty("in");
                check(input.GetProperty("title").GetString() == "  Goal title  " && input.TryGetProperty("proposal", out _) && input.TryGetProperty("id", out _) && input.TryGetProperty("at", out _),
                    "order.contract GoalProposalCreate wire request carries proposal/id/at/title");
            }
            // 复用同一个调用方 proposal 再建一单：每次请求都必须 DeepClone，不能 second call 报 already has a parent。
            var again = svc.GoalProposalCreate(proposal, null, "2026-12-27T00:00:00+08:00");
            using (var doc = JsonDocument.Parse(lastRequest))
            {
                var input = doc.RootElement.GetProperty("in");
                check(!input.TryGetProperty("title", out _) && input.GetProperty("at").GetString() == "2026-12-27T00:00:00+08:00", "order.contract GoalProposalCreate omits blank title and honors explicit at");
            }
            check(again.Ok && again.Result?["path"]?.GetValue<string>() is { Length: > 0 } second && second != madePath && File.Exists(second) && proposal.Parent is null,
                "order.contract GoalProposalCreate reuses caller proposal without reparenting");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    // SetParams：核心校验/编辑/canonical 失败与锁内内容 CAS 竞态；只有全部成功且磁盘未被外部改写才落盘。
    private static void ParamsCoreFailuresAndRace(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("order-contract-params");
        try
        {
            var ordersDir = Path.Combine(home, "orders");
            Directory.CreateDirectory(ordersDir);
            CoreTestSupport.WriteJson(Path.Combine(home, "recipes", "rcp-x.json"), new JsonObject { ["id"] = "rcp-x", ["parameter_schema"] = ParamsSchema() });
            var path = Path.Combine(ordersDir, "po_params.json");
            var original = new JsonObject { ["schema"] = "nf-production-order/1", ["id"] = "po_params", ["state"] = "draft", ["revision"] = 1, ["recipe"] = new JsonObject { ["id"] = "rcp-x" } };
            CoreTestSupport.WriteJson(path, original);
            var validDoc = original.DeepClone().AsObject();
            Func<string, string?>? handler = null;
            using var client = CoreNative.CreateForTest(request => handler!(request));
            var svc = new ProductionOrderService(client, home);
            var ops = new List<string>();
            string validate = "", edit = "", canonical = "", checkResponse = "";
            var raceArmed = false;
            handler = request =>
            {
                var op = Op(request);
                ops.Add(op);
                if (op == "param-validate") return validate;
                if (op == "order-check") return checkResponse;
                if (op == "order-edit")
                {
                    if (raceArmed)
                    {
                        // 非配合写者在锁内读取之后、写回之前改了文件：第二道内容 CAS 必须拒绝覆盖。
                        File.WriteAllText(path, "external-writer");
                    }
                    return edit;
                }
                if (op == "canonical") return canonical;
                return Env(ok: false, exit: 1, error: Error("NF-TEST-UNEXPECTED", op));
            };
            var raw = File.ReadAllText(path);
            var values = new JsonObject { ["tone"] = "formal" };

            validate = Env(ok: false, exit: 1, error: Error("NF-PARAM-ERR", "validate transport failed", "fix validate", 1));
            ops.Clear();
            var vErr = svc.SetParams("po_params", values);
            check(!vErr.Ok && vErr.Error?.Code == "NF-PARAM-ERR" && !ops.Contains("order-edit"), "order.contract SetParams propagates param-validate failure before edit");
            check(File.ReadAllText(path) == raw, "order.contract param-validate failure leaves order bytes unchanged");

            validate = Env(new JsonObject { ["ok"] = false, ["issues"] = new JsonArray(new JsonObject { ["code"] = "NF-PARAM-003", ["message"] = "bad tone", ["fix"] = "choose formal" }) });
            ops.Clear();
            var bad = svc.SetParams("po_params", values);
            check(!bad.Ok && bad.Error?.Code == "NF-PARAM-003" && bad.Error.Message == "bad tone" && bad.Error.Fix == "choose formal" && bad.Exit == 1,
                "order.contract SetParams maps first validation issue to CoreError");
            check(!ops.Contains("order-edit") && File.ReadAllText(path) == raw, "order.contract invalid params never reach order-edit");

            validate = Env(new JsonObject { ["ok"] = true, ["schema_digest"] = "digest-1" });
            edit = Env(ok: false, exit: 2, error: Error("NF-EDIT-ERR", "edit failed", "fix edit", 2));
            ops.Clear();
            var editErr = svc.SetParams("po_params", values);
            check(!editErr.Ok && editErr.Error?.Code == "NF-EDIT-ERR" && ops.Contains("order-edit") && File.ReadAllText(path) == raw, "order.contract order-edit failure is propagated with no write");

            edit = Env(new JsonObject { ["order"] = validDoc.DeepClone() });
            canonical = Env(ok: false, exit: 2, error: Error("NF-CANON-ERR", "canonical failed", "fix canon", 2));
            ops.Clear();
            var canonErr = svc.SetParams("po_params", values);
            check(!canonErr.Ok && canonErr.Error?.Code == "NF-CANON-ERR" && File.ReadAllText(path) == raw, "order.contract SetParams propagates canonical failure with no write");
            canonical = Env(new JsonObject { ["canonical"] = "" });
            var emptyCanon = svc.SetParams("po_params", values);
            check(!emptyCanon.Ok && emptyCanon.Error?.Code == "NF-E-002" && File.ReadAllText(path) == raw, "order.contract SetParams rejects empty canonical text with no write");

            // expectedDigest 读时 CAS：revision 对上了还要 core order-check；check 失败要原样返回且零写。
            checkResponse = Env(ok: false, exit: 1, error: Error("NF-CHECK-ERR", "check failed", "fix check", 1));
            validate = Env(new JsonObject { ["ok"] = true, ["schema_digest"] = "digest-1" });
            canonical = Env(new JsonObject { ["canonical"] = "{\"should\":\"not-write\"}" });
            ops.Clear();
            var checkErr = svc.SetParams("po_params", values, 1, "expected-digest");
            check(!checkErr.Ok && checkErr.Error?.Code == "NF-CHECK-ERR" && !ops.Contains("order-edit") && File.ReadAllText(path) == raw,
                "order.contract SetParams digest CAS check failure propagates before edit");

            // 锁内写回第二道防线：外部写者改了 raw 对应的文件，AtomicFile.WriteAllTextIfUnchanged 返回 false → NF-ORD-008。
            checkResponse = Env(new JsonObject { ["valid"] = true });
            edit = Env(new JsonObject { ["order"] = validDoc.DeepClone() });
            canonical = Env(new JsonObject { ["canonical"] = "{\"should\":\"not-write\"}" });
            raceArmed = true; ops.Clear();
            var raced = svc.SetParams("po_params", values, 1);
            check(!raced.Ok && raced.Error?.Code == "NF-ORD-008" && raced.Exit == 2 && ops.Contains("order-edit") && ops.Contains("canonical"),
                "order.contract SetParams rejects a file changed after lock-in read (NF-ORD-008)");
            check(File.ReadAllText(path) == "external-writer", "order.contract content CAS preserves the external writer bytes");
            raceArmed = false;
            CoreTestSupport.WriteJson(path, original);
            raw = File.ReadAllText(path);
            var ok = svc.SetParams("po_params", values, 1);
            check(ok.Ok && File.ReadAllText(path) == "{\"should\":\"not-write\"}", "order.contract SetParams writes canonical text when CAS still matches");
            check(ok.Result?["order"] is JsonObject, "order.contract SetParams success returns edited order");

            // ParamsView 的两段 core 调用：param-validate 或 param-table 失败都必须原样返回。
            validate = Env(ok: false, exit: 1, error: Error("NF-PV-VALIDATE", "validate failed", "fix", 1));
            var pvErr = svc.ParamsView(original);
            check(!pvErr.Ok && pvErr.Error?.Code == "NF-PV-VALIDATE", "order.contract ParamsView propagates param-validate failure");
            validate = Env(new JsonObject { ["ok"] = true, ["schema_digest"] = "digest-1" });
            handler = request =>
            {
                var op = Op(request);
                if (op == "param-validate") return validate;
                if (op == "param-table") return Env(ok: false, exit: 1, error: Error("NF-PV-TABLE", "table failed", "fix", 1));
                return Env(ok: false, exit: 1, error: Error("NF-TEST-UNEXPECTED", op));
            };
            var tableErr = svc.ParamsView(original);
            check(!tableErr.Ok && tableErr.Error?.Code == "NF-PV-TABLE", "order.contract ParamsView propagates param-table failure");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    // LockChangeLatest：apply-upgrades 成功后的换锁请求字段、失败/缺 lock 的短路，以及 LockShow 对升级失败不伪造成功。
    private static void LockChangeFakeCore(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("order-contract-lock");
        try
        {
            var orderPath = Path.Combine(home, "orders", "po_lockfake.json");
            CoreTestSupport.WriteJson(orderPath, Obj("{\"schema\":\"nf-production-order/1\",\"id\":\"po_lockfake\",\"title\":\"Lock fake\",\"state\":\"draft\",\"revision\":1,\"runs\":[{\"run_dir\":\"runs/po_lockfake/r1\"}]}"));
            CoreTestSupport.WriteJson(Path.Combine(home, "runs", "po_lockfake", "r1", "lock.json"), Obj("{\"schema\":\"nf-run-lock/1\",\"lock_digest\":\"old\",\"packages\":[]}"));
            CoreTestSupport.WriteJson(Path.Combine(home, "catalog.json"), Obj("{\"schema\":\"nf-run-lock-catalog/1\",\"packages\":[]}"));
            Func<string, string?>? handler = null;
            using var client = CoreNative.CreateForTest(request => handler!(request));
            var svc = new ProductionOrderService(client, home);
            string applyResponse = "", changeResponse = "", upgradeResponse = "";
            string? applyRequest = null, changeRequest = null;
            handler = request =>
            {
                var op = Op(request);
                if (op == "canonical") return Env(new JsonObject { ["digest"] = "order-digest" });
                if (op == "run-lock-apply-upgrades") { applyRequest = request; return applyResponse; }
                if (op == "run-lock-change") { changeRequest = request; return changeResponse; }
                if (op == "run-lock-upgrades") return upgradeResponse;
                return Env(ok: false, exit: 1, error: Error("NF-TEST-UNEXPECTED", op));
            };
            var newLock = new JsonObject { ["schema"] = "nf-run-lock/1", ["lock_digest"] = "new" };
            applyResponse = Env(new JsonObject { ["lock"] = newLock.DeepClone() });
            changeResponse = Env(new JsonObject { ["saved"] = true });
            applyRequest = changeRequest = null;
            var ok = svc.LockChangeLatest("po_lockfake", "  migrate lock  ", "  ", true, "  digestX  ");
            check(ok.Ok && applyRequest is not null && changeRequest is not null, "order.contract LockChangeLatest confirms and sends both core ops");
            if (applyRequest is not null && changeRequest is not null)
            {
                using var ap = JsonDocument.Parse(applyRequest);
                var ai = ap.RootElement.GetProperty("in");
                check(ai.GetProperty("lock").GetProperty("lock_digest").GetString() == "old" && ai.GetProperty("order").GetProperty("id").GetString() == "po_lockfake" && ai.GetProperty("catalog").GetProperty("schema").GetString() == "nf-run-lock-catalog/1" && ai.GetProperty("at").GetString() is { Length: > 0 },
                    "order.contract run-lock-apply-upgrades receives current lock/order/catalog/at");
                using var ch = JsonDocument.Parse(changeRequest);
                var ci = ch.RootElement.GetProperty("in");
                check(ci.GetProperty("root").GetString() == home && ci.GetProperty("order_id").GetString() == "po_lockfake" && ci.GetProperty("new_lock").GetProperty("lock_digest").GetString() == "new",
                    "order.contract run-lock-change receives root/order_id/new_lock");
                check(ci.GetProperty("confirm").GetBoolean() && ci.GetProperty("reason").GetString() == "migrate lock" && ci.GetProperty("by").GetString() == "ui" && ci.GetProperty("expected_lock_digest").GetString() == "digestX",
                    "order.contract run-lock-change trims reason/by/digest and defaults blank by to ui");
                check(ci.GetProperty("at").GetString() == ai.GetProperty("at").GetString(), "order.contract run-lock-change reuses apply timestamp");
            }

            applyRequest = changeRequest = null;
            var named = svc.LockChangeLatest("po_lockfake", "reason", "  reviewer  ", true, "   ");
            check(named.Ok && changeRequest is not null, "order.contract LockChangeLatest second confirm succeeds");
            if (changeRequest is not null)
            {
                using var ch = JsonDocument.Parse(changeRequest);
                var ci = ch.RootElement.GetProperty("in");
                check(ci.GetProperty("by").GetString() == "reviewer" && !ci.TryGetProperty("expected_lock_digest", out _),
                    "order.contract LockChangeLatest trims nonblank by and omits blank expected digest");
            }

            applyRequest = changeRequest = null;
            applyResponse = Env(ok: false, exit: 1, error: Error("NF-APPLY-1", "apply failed", "fix apply", 1));
            var applyErr = svc.LockChangeLatest("po_lockfake", "reason", "ui", true);
            check(!applyErr.Ok && applyErr.Error?.Code == "NF-APPLY-1" && changeRequest is null, "order.contract failed apply-upgrades never invokes run-lock-change");
            applyRequest = changeRequest = null;
            applyResponse = Env(new JsonObject { ["ok"] = true });
            var noLock = svc.LockChangeLatest("po_lockfake", "reason", "ui", true);
            check(!noLock.Ok && noLock.Error?.Code == "NF-LOCK-022" && noLock.Exit == 1 && changeRequest is null, "order.contract apply-upgrades without lock result reports NF-LOCK-022 and does not write");

            upgradeResponse = Env(ok: false, exit: 1, error: Error("NF-UPGRADE-1", "upgrade lookup failed", "fix upgrade", 1));
            var show = svc.LockShow("po_lockfake");
            check(show.Ok && show.Result?["upgrades"]?["ok"]?.GetValue<bool>() == false, "order.contract LockShow keeps lock display when advisory upgrade lookup fails");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static JsonObject ParamsSchema() =>
        Obj("{\"type\":\"object\",\"additionalProperties\":false,\"properties\":{\"tone\":{\"type\":\"string\",\"enum\":[\"formal\",\"friendly\"]}},\"required\":[\"tone\"]}");
}
