using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Diagnostics.CodeAnalysis;
using NFStudio.CoreClient;
using NFStudio.App.Core.Domain.Orders;
using CoreNative = NFStudio.CoreClient.CoreClient;
using JObj = System.Text.Json.Nodes.JsonObject;

namespace NFStudio.App.Core;

/// <summary>生产单列表里的一行（只读摘要；状态/下一步由核心 order-check 派生）。</summary>
public sealed record ProductionOrderSummary(
    string Id,
    string Title,
    string State,
    long Revision,
    string NextAction,
    string UpdatedAt,
    string LatestRun,
    string Path);

public sealed record ProductionOrderIssue(string File, string Message);

public sealed record ProductionOrderList(
    IReadOnlyList<ProductionOrderSummary> Items,
    IReadOnlyList<ProductionOrderIssue> Invalid);

/// <summary>V6-01 Studio 面：读 &lt;data_root&gt;/orders/*.json，经核心 order-check 取派生值；新建走 order-new + canonical + 原子写。</summary>
public sealed class ProductionOrderService : IOrdersService
{
    private readonly CoreNative _client;
    private readonly string _root;

    public ProductionOrderService(CoreNative client, string? home = null)
    {
        _client = client;
        _root = Path.Combine(home ?? HomePaths.DataHome(), "orders");
    }

    public string Root => _root;

    private static string Str(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return ""; }
    }

    private static long Long(JsonNode? node, long fallback = 0)
    {
        if (node is null) return fallback;
        try { return node.GetValue<long>(); } catch { return fallback; }
    }

    private static JsonObject ReadObject(string path, string kind) =>
        JsonNode.Parse(File.ReadAllText(path)) as JsonObject
        ?? throw new InvalidOperationException(kind + CoreUxText.Get("UxCode_ProdOrder_001"));

    private static string LatestRunId(JsonObject summary) => summary["latest_run"] is JsonObject run
        ? Str(run["run_id"]) : Str(summary["latest_run"]);

    public ProductionOrderList List()
    {
        if (!Directory.Exists(_root)) return new(Array.Empty<ProductionOrderSummary>(), Array.Empty<ProductionOrderIssue>());
        // Older cores only match lowercase ".json". Keep Windows extension semantics and
        // a complete diagnostic row for every file if a file changes during enumeration.
        var files = new HashSet<string>(StringComparer.Ordinal);
        foreach (var path in Directory.EnumerateFiles(_root, "*.json"))
        {
            if (!path.EndsWith(".json", StringComparison.Ordinal) || !files.Add(Path.GetFileName(path)))
                return ListIndividually();
        }
        if (_client is null) return ListIndividually();
        var result = _client.Call("order-list", new JsonObject { ["dir"] = _root });
        if (!result.Ok || result.Result?["orders"] is not JsonArray orders ||
            result.Result?["invalid"] is not JsonArray invalid || orders.Count + invalid.Count != files.Count)
            return ListIndividually();

        var rows = new List<ProductionOrderSummary>(orders.Count);
        var issues = new List<ProductionOrderIssue>(invalid.Count);
        foreach (var node in orders)
        {
            if (node is not JsonObject summary) return ListIndividually();
            var name = Str(summary["file"]);
            if (!files.Remove(name)) return ListIndividually();
            rows.Add(new ProductionOrderSummary(Str(summary["id"]), Str(summary["title"]), Str(summary["state"]),
                Long(summary["revision"]), Str(summary["next_action"]), Str(summary["updated_at"]),
                LatestRunId(summary), Path.Combine(_root, name)));
        }
        foreach (var node in invalid)
        {
            if (node is not JsonObject issue) return ListIndividually();
            var name = Str(issue["file"]);
            if (!files.Remove(name)) return ListIndividually();
            issues.Add(new(name, Str(issue["error"]?["message"])));
        }
        return new(rows.OrderBy(row => row.Path, StringComparer.OrdinalIgnoreCase).ToList(),
            issues.OrderBy(issue => issue.File, StringComparer.OrdinalIgnoreCase).ToList());
    }

    private ProductionOrderList ListIndividually()
    {
        var items = new List<ProductionOrderSummary>();
        var invalid = new List<ProductionOrderIssue>();
        if (!Directory.Exists(_root)) return new ProductionOrderList(items, invalid);
        foreach (var file in Directory.EnumerateFiles(_root, "*.json").OrderBy(f => f, StringComparer.OrdinalIgnoreCase))
        {
            try
            {
                var doc = ReadObject(file, "");
                var check = _client.Call(CoreOps.op_order_check, new JsonObject { ["order"] = doc.DeepClone() });
                if (!check.Ok)
                {
                    invalid.Add(new ProductionOrderIssue(Path.GetFileName(file), check.Error?.Message ?? CoreUxText.Get("UxCode_ProdOrder_002")));
                    continue;
                }
                if (check.Result?["valid"]?.GetValue<bool>() != true)
                {
                    var issue = (check.Result?["issues"] as JsonArray)?.FirstOrDefault();
                    invalid.Add(new ProductionOrderIssue(Path.GetFileName(file), Str(issue?["message"])));
                    continue;
                }
                var summary = check.Result?["summary"] as JsonObject;
                if (summary is null)
                {
                    invalid.Add(new ProductionOrderIssue(Path.GetFileName(file), CoreUxText.Get("UxCode_ProdOrder_003")));
                    continue;
                }
                items.Add(new ProductionOrderSummary(
                    Str(summary["id"]), Str(summary["title"]), Str(summary["state"]),
                    Long(summary["revision"]), Str(summary["next_action"]),
                    Str(summary["updated_at"]), LatestRunId(summary), file));
            }
            catch (Exception ex)
            {
                invalid.Add(new ProductionOrderIssue(Path.GetFileName(file), ex.Message));
            }
        }
        return new ProductionOrderList(items, invalid);
    }

    /// <summary>A-02：列表 typed 读视图（OrderRowView/OrderIssueView）；订单摘要映射失败归入 invalid，不丢文件。</summary>
    public OrderListSnapshot ListOrders()
    {
        var legacy = List();
        var rows = new List<OrderRowView>(legacy.Items.Count);
        var invalid = new List<OrderIssueView>(legacy.Invalid.Count);
        foreach (var issue in legacy.Invalid)
            invalid.Add(new OrderIssueView(issue.File, issue.Message));
        foreach (var item in legacy.Items)
        {
            try { rows.Add(OrderRowView.FromSummary(item)); }
            catch (OrderParseException ex) { invalid.Add(new OrderIssueView(Path.GetFileName(item.Path), ex.Message)); }
        }
        return new OrderListSnapshot(rows, invalid);
    }

    /// <summary>读一个生产单：成功时 Result={valid,...order-check..., order:doc}；非法时 Ok=false + NF-ORD-007。</summary>
    public CoreResponse Read(string path)
    {
        if (!File.Exists(path))
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-006", CoreUxText.Get("UxCode_ProdOrder_004") + path, CoreUxText.Get("UxCode_ProdOrder_005"), 2));
        JsonObject doc;
        try
        {
            doc = ReadObject(path, "");
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 1, null, new CoreError("NF-ORD-007", CoreUxText.Get("UxCode_ProdOrder_006") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_007"), 1));
        }
        var check = _client.Call(CoreOps.op_order_check, new JsonObject { ["order"] = doc.DeepClone() });
        if (!check.Ok) return check;
        if (check.Result?["valid"]?.GetValue<bool>() != true)
        {
            var issue = (check.Result?["issues"] as JsonArray)?.FirstOrDefault();
            return new CoreResponse(false, 1, null, new CoreError("NF-ORD-007", CoreUxText.Get("UxCode_ProdOrder_008") + Str(issue?["message"]), CoreUxText.Get("UxCode_ProdOrder_009"), 1));
        }
        var detail = check.Result.DeepClone().AsObject();
        detail["order"] = doc.DeepClone();
        return new CoreResponse(true, 0, detail, null);
    }

    /// <summary>A-02/A-03：详情 typed 读视图；先过 core order-check/Read，再由 OrderParser 解析（错误带 JSON 路径）。</summary>
    public OrderDetailResult ReadOrderDetail(string path)
    {
        var res = Read(path);
        if (!res.Ok) return OrderDetailResult.Fail(ToOrderFailure(res.Error));
        if (res.Result?["order"] is not JsonObject doc)
            return OrderDetailResult.Fail(new OrderFailure("NF-ORD-007", CoreUxText.Get("UxCode_ProdOrder_010"), CoreUxText.Get("UxCode_ProdOrder_011")));
        try
        {
            var view = OrderParser.Parse(doc);
            var canonical = NodeText(res.Result?["canonical_digest"]);
            var latestRun = NodeText(res.Result?["latest_run"]);
            return OrderDetailResult.Success(OrderDetailView.From(view, path, canonical, latestRun));
        }
        catch (OrderParseException ex)
        {
            return OrderDetailResult.Fail(new OrderFailure("NF-ORD-007", ex.Message, CoreUxText.Get("UxCode_ProdOrder_012") + ex.Path + CoreUxText.Get("UxCode_ProdOrder_013")));
        }
    }

    /// <summary>展示文本取值：字符串原样；其它 JSON 值 / null 保持旧页面 Str 语义（null → 空串）。</summary>
    private static string NodeText(JsonNode? node)
    {
        if (node is null) return "";
        if (node is JsonValue value && value.TryGetValue<string>(out var text)) return text ?? "";
        return node.ToJsonString();
    }

    /// <summary>新建空白 draft：order-new → canonical → 同目录临时文件 → File.Move 替换。</summary>
    public CoreResponse CreateDraft(string title, string? deliveryFormId = null)
    {
        if (string.IsNullOrWhiteSpace(title))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Get("UxCode_ProdOrder_014"), CoreUxText.Get("UxCode_ProdOrder_015"), 2));
        try { Directory.CreateDirectory(_root); }
        catch (Exception ex)
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_ProdOrder_016") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_017"), 2));
        }
        string id = "";
        for (var attempt = 0; attempt < 8; attempt++)
        {
            var stamp = DateTimeOffset.UtcNow.ToString("yyyyMMdd-HHmmss");
            var hex = Convert.ToHexString(RandomNumberGenerator.GetBytes(3)).ToLowerInvariant();
            id = $"po_{stamp}-{hex}";
            if (!File.Exists(Path.Combine(_root, id + ".json"))) break;
        }
        if (id.Length == 0 || File.Exists(Path.Combine(_root, id + ".json")))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_ProdOrder_018"), CoreUxText.Get("UxCode_ProdOrder_019"), 2));
        var at = DateTimeOffset.UtcNow.ToString("O");
        if (string.IsNullOrWhiteSpace(deliveryFormId))
            return new CoreResponse(false, 3, null, new CoreError("NF-DF-007", CoreUxText.Get("UxCode_ProdOrder_020"), CoreUxText.Get("UxCode_ProdOrder_021"), 3));
        var made = _client.Call(CoreOps.op_order_new, new JsonObject { ["id"] = id, ["title"] = title, ["at"] = at, ["actor"] = "user", ["delivery_form"] = deliveryFormId.Trim() });
        if (!made.Ok) return made;
        var madeResult = made.Result.Require();
        var order = made.Result?["order"] as JsonObject;
        if (order is null)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_ProdOrder_022"), CoreUxText.Get("UxCode_ProdOrder_011"), 4));
        var canonical = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = order.DeepClone() });
        if (!canonical.Ok) return canonical;
        var text = Str(canonical.Result?["canonical"]);
        if (text.Length == 0)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_ProdOrder_023"), CoreUxText.Get("UxCode_ProdOrder_011"), 4));
        var path = Path.Combine(_root, id + ".json");
        var temp = Path.Combine(_root, ".nf-order-" + Guid.NewGuid().ToString("N") + ".tmp");
        // 新建也是订单文件写入口：与 SetParams/order_cmd._locked 同一 orders/<id>.lock 统一锁；锁内复核不存在，绝不覆盖。
        using var orderLock = OrderFileLock.TryAcquire(_root, id, out var busyDetail);
        if (orderLock is null)
            return LockError("NF-ORD-008", CoreUxText.Format("UxCode_ProdOrder_LockBusyMessage", id, busyDetail), CoreUxText.Get("UxCode_ProdOrder_LockBusyFix"), 2);
        if (File.Exists(path))
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-009", CoreUxText.Get("UxCode_ProdOrder_018") + ": " + id, CoreUxText.Get("UxCode_ProdOrder_019"), 2));
        try
        {
            AtomicFile.WriteAllText(temp, text, new UTF8Encoding(false));
            File.Move(temp, path, false);
        }
        catch (Exception ex)
        {
            try { if (File.Exists(temp)) File.Delete(temp); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_ProdOrder_024") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_017"), 2));
        }
        var result = madeResult.DeepClone().AsObject();
        result["path"] = path;
        return new CoreResponse(true, 0, result, null);
    }

    /// <summary>A-03：IOrdersService 的 typed 新建入口；委托既有 CreateDraft（order-new + canonical + 原子写）。</summary>
    public OrderCreateResult CreateOrderDraft(string title, string? deliveryFormId)
    {
        var res = CreateDraft(title, deliveryFormId ?? "");
        if (!res.Ok) return new OrderCreateResult(false, "", ToOrderFailure(res.Error));
        var path = (string?)res.Result?["path"] ?? "";
        return new OrderCreateResult(true, path, null);
    }

    /// <summary>V6-02 干跑：生产单 × nf-assembly-plan/2 → 核心 assemble-dry-run（nf-dry-run/1）。
    /// 只读：不建 run、不写产物、不拿锁；失败时返回核心的 NF-DRY-* 错误（带 fix）。</summary>
    public CoreResponse DryRun(string orderPath, string planPath)
    {
        if (!File.Exists(orderPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-006", CoreUxText.Get("UxCode_ProdOrder_004") + orderPath, CoreUxText.Get("UxCode_ProdOrder_005"), 2));
        if (string.IsNullOrWhiteSpace(planPath) || !File.Exists(planPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_ProdOrder_025") + planPath, CoreUxText.Get("UxCode_ProdOrder_026"), 2));
        JsonObject orderDoc, planDoc;
        try
        {
            orderDoc = ReadObject(orderPath, CoreUxText.Get("UxCode_ProdOrder_027"));
            planDoc = ReadObject(planPath, CoreUxText.Get("UxCode_ProdOrder_028"));
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 1, null, new CoreError("NF-DRY-006", CoreUxText.Get("UxCode_ProdOrder_029") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_030"), 1));
        }
        return _client.Call(CoreOps.op_assemble_dry_run, new JsonObject
        {
            ["order"] = orderDoc.DeepClone(),
            ["plan"] = planDoc.DeepClone(),
        });
    }

    /// <summary>V6-03 解释：读最新 run 的 provenance.json → core assemble-explain（list 或来源卡）。
    /// 只读；无 provenance → NF-EXPL-007；无 run → NF-EXPL-008。</summary>
    public CoreResponse Explain(string orderPath, string? fragmentId = null)
    {
        if (!File.Exists(orderPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-006", CoreUxText.Get("UxCode_ProdOrder_004") + orderPath, CoreUxText.Get("UxCode_ProdOrder_005"), 2));
        JsonObject doc;
        try
        {
            doc = ReadObject(orderPath, CoreUxText.Get("UxCode_ProdOrder_027"));
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 1, null, new CoreError("NF-ORD-007", CoreUxText.Get("UxCode_ProdOrder_006") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_007"), 1));
        }
        var runs = doc["runs"] as JsonArray;
        if (runs is null || runs.Count == 0)
            return new CoreResponse(false, 2, null, new CoreError("NF-EXPL-008", CoreUxText.Get("UxCode_ProdOrder_031"), CoreUxText.Get("UxCode_ProdOrder_032"), 2));
        var rref = runs[^1] as JsonObject;
        var ordersDir = Path.GetDirectoryName(orderPath) ?? "";
        var root = Path.GetDirectoryName(ordersDir) ?? ordersDir;
        var rel = (rref?["run_dir"]?.GetValue<string>() ?? "").Replace('/', Path.DirectorySeparatorChar);
        var runDir = Path.Combine(root, rel);
        var provPath = Path.Combine(runDir, "provenance.json");
        if (!File.Exists(provPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-EXPL-007", CoreUxText.Get("UxCode_ProdOrder_033") + provPath, CoreUxText.Get("UxCode_ProdOrder_034"), 2));
        try
        {
            var prov = JsonNode.Parse(File.ReadAllText(provPath)) as JsonObject ?? throw new InvalidOperationException(CoreUxText.Get("UxCode_ProdOrder_035"));
            var runState = JsonNode.Parse(File.ReadAllText(Path.Combine(runDir, "run.json"))) as JsonObject ?? throw new InvalidOperationException(CoreUxText.Get("UxCode_ProdOrder_036"));
            var payload = new JsonObject { ["provenance"] = prov.DeepClone(), ["order"] = doc.DeepClone(), ["run"] = runState.DeepClone() };
            var planPath = Path.Combine(runDir, "plan.json");
            if (File.Exists(planPath)) payload["plan"] = JsonNode.Parse(File.ReadAllText(planPath))?.DeepClone();
            var artRel = prov["artifact"]?.GetValue<string>() ?? "";
            var artPath = Path.Combine(runDir, artRel.Replace('/', Path.DirectorySeparatorChar));
            if (artRel.Length > 0 && File.Exists(artPath)) payload["artifact"] = File.ReadAllText(artPath);
            if (!string.IsNullOrEmpty(fragmentId)) payload["fragment_id"] = fragmentId;
            return _client.Call(CoreOps.op_assemble_explain, payload);
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 1, null, new CoreError("NF-EXPL-005", CoreUxText.Get("UxCode_ProdOrder_037") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_038"), 1));
        }
    }

    /// <summary>V6-05 可满足性预检：order × plan × inventory 快照 → core order-can-build（nf-can-build/1）。
    /// 只读：不写盘、不拿锁、不建 run；inventoryPath 为空时读数据根的 inventory.json（没有 → verdict=unknown）。</summary>
    public CoreResponse CanBuild(string orderPath, string planPath, string inventoryPath = "")
    {
        if (!File.Exists(orderPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-006", CoreUxText.Get("UxCode_ProdOrder_004") + orderPath, CoreUxText.Get("UxCode_ProdOrder_005"), 2));
        if (string.IsNullOrWhiteSpace(planPath) || !File.Exists(planPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_ProdOrder_025") + planPath, CoreUxText.Get("UxCode_ProdOrder_026"), 2));
        JsonObject orderDoc, planDoc;
        try
        {
            orderDoc = ReadObject(orderPath, CoreUxText.Get("UxCode_ProdOrder_027"));
            planDoc = ReadObject(planPath, CoreUxText.Get("UxCode_ProdOrder_028"));
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 1, null, new CoreError("NF-CAN-002", CoreUxText.Get("UxCode_ProdOrder_039") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_030"), 1));
        }
        var req = new JsonObject
        {
            ["order"] = orderDoc.DeepClone(),
            ["plan"] = planDoc.DeepClone(),
        };
        var invPath = inventoryPath;
        if (string.IsNullOrWhiteSpace(invPath))
        {
            var ordersDir = Path.GetDirectoryName(Path.GetFullPath(orderPath)) ?? "";
            var dataRoot = Path.GetDirectoryName(ordersDir) ?? ordersDir;
            var def = Path.Combine(dataRoot, "inventory.json");
            if (File.Exists(def)) invPath = def;
        }
        if (!string.IsNullOrWhiteSpace(invPath))
        {
            if (!File.Exists(invPath))
                return new CoreResponse(false, 2, null, new CoreError("NF-CAN-007", CoreUxText.Get("UxCode_ProdOrder_040") + invPath, CoreUxText.Get("UxCode_ProdOrder_041"), 2));
            try
            {
                var invDoc = JsonNode.Parse(File.ReadAllText(invPath)) as JsonObject
                    ?? throw new InvalidOperationException(CoreUxText.Get("UxCode_ProdOrder_042"));
                req["inventory"] = invDoc.DeepClone();
            }
            catch (Exception ex)
            {
                return new CoreResponse(false, 1, null, new CoreError("NF-CAN-001", CoreUxText.Get("UxCode_ProdOrder_043") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_044"), 1));
            }
        }
        return _client.Call(CoreOps.op_order_can_build, req);
    }

    /// <summary>V6-06：样张 markdown + nf-md-spec/1 → core order-from-goal（nf-order-proposal/1）。只读。</summary>
    public CoreResponse GoalProposal(string samplePath, string specPath, string candidatesPath = "")
    {
        var req = new JsonObject();
        if (!string.IsNullOrWhiteSpace(samplePath))
        {
            if (!File.Exists(samplePath))
                return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_ProdOrder_045") + samplePath, CoreUxText.Get("UxCode_ProdOrder_046"), 2));
            req["sample"] = File.ReadAllText(samplePath);
            req["sample_name"] = Path.GetFileName(samplePath);
        }
        if (!string.IsNullOrWhiteSpace(specPath))
        {
            if (!File.Exists(specPath))
                return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_ProdOrder_047") + specPath, CoreUxText.Get("UxCode_ProdOrder_048"), 2));
            try { req["spec"] = JsonNode.Parse(File.ReadAllText(specPath))?.DeepClone(); }
            catch (Exception ex) { return new CoreResponse(false, 1, null, new CoreError("NF-GOAL-001", CoreUxText.Get("UxCode_ProdOrder_049") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_050"), 1)); }
        }
        if (!string.IsNullOrWhiteSpace(candidatesPath))
        {
            if (!File.Exists(candidatesPath))
                return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_ProdOrder_051") + candidatesPath, CoreUxText.Get("UxCode_ProdOrder_052"), 2));
            try { req["candidates"] = JsonNode.Parse(File.ReadAllText(candidatesPath))?.DeepClone(); }
            catch (Exception ex) { return new CoreResponse(false, 1, null, new CoreError("NF-GOAL-001", CoreUxText.Get("UxCode_ProdOrder_053") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_054"), 1)); }
        }
        return _client.Call(CoreOps.op_order_from_goal, req);
    }

    /// <summary>V6-06：proposal + edits → core order-proposal-edit（新 proposal_digest）。</summary>
    public CoreResponse GoalProposalEdit(JsonObject proposal, JsonArray edits)
    {
        return _client.Call(CoreOps.op_order_proposal_edit, new JsonObject
        {
            ["proposal"] = proposal.DeepClone(),
            ["edits"] = edits.DeepClone(),
        });
    }

    /// <summary>V6-06：已确认 proposal → core order-from-proposal → 落一份 draft（不 release / 不 run）。</summary>
    public CoreResponse GoalProposalCreate(JsonObject proposal, string? title = null, string? at = null)
    {
        string id = "";
        for (var attempt = 0; attempt < 8; attempt++)
        {
            var stamp = DateTimeOffset.UtcNow.ToString("yyyyMMdd-HHmmss");
            var hex = Convert.ToHexString(RandomNumberGenerator.GetBytes(3)).ToLowerInvariant();
            id = $"po_{stamp}-{hex}";
            if (!File.Exists(Path.Combine(_root, id + ".json"))) break;
        }
        if (id.Length == 0 || File.Exists(Path.Combine(_root, id + ".json")))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_ProdOrder_018"), CoreUxText.Get("UxCode_ProdOrder_019"), 2));
        var req = new JsonObject
        {
            ["proposal"] = proposal.DeepClone(),
            ["id"] = id,
            ["at"] = at ?? DateTimeOffset.UtcNow.ToString("O"),
        };
        if (!string.IsNullOrWhiteSpace(title)) req["title"] = title;
        var made = _client.Call(CoreOps.op_order_from_proposal, req);
        if (!made.Ok) return made;
        var madeResult = made.Result.Require();
        var order = made.Result?["order"] as JsonObject;
        if (order is null)
            return new CoreResponse(false, 4, null, new CoreError("NF-GOAL-007", CoreUxText.Get("UxCode_ProdOrder_055"), CoreUxText.Get("UxCode_ProdOrder_011"), 4));
        var canonical = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = order.DeepClone() });
        if (!canonical.Ok) return canonical;
        var text = Str(canonical.Result?["canonical"]);
        if (text.Length == 0)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_ProdOrder_023"), CoreUxText.Get("UxCode_ProdOrder_011"), 4));
        var path = Path.Combine(_root, id + ".json");
        var temp = Path.Combine(_root, ".nf-goal-" + Guid.NewGuid().ToString("N") + ".tmp");
        // 新建也是订单文件写入口：与 SetParams/order_cmd._locked 同一 orders/<id>.lock 统一锁；锁内复核不存在，绝不覆盖。
        using var orderLock = OrderFileLock.TryAcquire(_root, id, out var busyDetail);
        if (orderLock is null)
            return LockError("NF-ORD-008", CoreUxText.Format("UxCode_ProdOrder_LockBusyMessage", id, busyDetail), CoreUxText.Get("UxCode_ProdOrder_LockBusyFix"), 2);
        if (File.Exists(path))
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-009", CoreUxText.Get("UxCode_ProdOrder_018") + ": " + id, CoreUxText.Get("UxCode_ProdOrder_019"), 2));
        try
        {
            Directory.CreateDirectory(_root);
            AtomicFile.WriteAllText(temp, text, new UTF8Encoding(false));
            File.Move(temp, path, false);
        }
        catch (Exception ex)
        {
            try { if (File.Exists(temp)) File.Delete(temp); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_ProdOrder_024") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_017"), 2));
        }
        var result = madeResult.DeepClone().AsObject();
        result["path"] = path;
        return new CoreResponse(true, 0, result, null);
    }


    /// <summary>V6-07：只读地址解析 → core address-resolve（nf-address-result/1）。store 由数据根构造。</summary>
    public CoreResponse AddressResolve(string address)
    {
        var store = BuildAddressStore();
        var res = _client.Call(CoreOps.op_address_resolve, new JsonObject { ["address"] = address, ["store"] = store });
        // SR-24：坏订单/坏 revision/坏 run 不再从地址解析里静默消失——结果附带 load_errors 让坏数据可见。
        if (res.Ok && res.StructuredContent is { } ro && store["load_errors"] is JsonArray { Count: > 0 } loadErrors)
            ro["load_errors"] = loadErrors.DeepClone();
        return res;
    }

    private JObj OrderAddrEntry(JObj doc)
    {
        var chk = _client.Call(CoreOps.op_order_check, new JObj { ["order"] = doc.DeepClone() });
        var ent = new JObj
        {
            ["id"] = Str(doc["id"]),
            ["revision"] = Long(doc["revision"], 1),
            ["title"] = Str(doc["title"]),
            ["state"] = Str(doc["state"]),
            ["canonical_digest"] = chk.Ok ? Str(chk.Result?["canonical_digest"]) : "",
        };
        var slots = new JsonArray();
        if (doc["inputs"] is JsonArray arr)
            foreach (var inp in arr) slots.Add(Str(inp?["slot"]));
        ent["slots"] = slots;
        return ent;
    }

    private JObj BuildAddressStore()
    {
        var loadErrors = new JsonArray();
        var store = new JObj
        {
            ["orders"] = new JsonArray(), ["revisions"] = new JsonArray(), ["runs"] = new JsonArray(),
            ["documents"] = new JsonArray(), ["modules"] = new JsonArray(), ["assets"] = new JsonArray(),
            ["aliases"] = new JsonArray(), ["forbidden"] = new JsonArray(),
        };
        var dataRoot = Path.GetDirectoryName(_root) ?? _root;
        try
        {
            LoadAddressOrders(store, loadErrors);
            LoadAddressRevisions(store, loadErrors);
            LoadAddressRuns(store, loadErrors, dataRoot);
            LoadAddressExtras(store, loadErrors, dataRoot);
            LoadAddressAliases(store, loadErrors, dataRoot);
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "address_store_load"); loadErrors.Add("address store: " + swallowedEx.Message); }
        if (loadErrors.Count > 0) store["load_errors"] = loadErrors;
        return store;
    }

    private void LoadAddressOrders(JObj store, JsonArray loadErrors)
    {
        if (!Directory.Exists(_root)) return;
        foreach (var f in Directory.EnumerateFiles(_root, "*.json").OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
        {
            try
            {
                var doc = JsonNode.Parse(File.ReadAllText(f)) as JObj;
                if (doc is null || Str(doc["schema"]) != "nf-production-order/1") continue;
                ((JsonArray)store["orders"].Require()).Add(OrderAddrEntry(doc));
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "address_order_load"); loadErrors.Add("order " + f + ": " + swallowedEx.Message); }
        }
    }

    private void LoadAddressRevisions(JObj store, JsonArray loadErrors)
    {
        if (!Directory.Exists(_root)) return;
        var revRoot = Path.Combine(_root, "revisions");
        if (!Directory.Exists(revRoot)) return;
        foreach (var d in Directory.EnumerateDirectories(revRoot))
            foreach (var f in Directory.EnumerateFiles(d, "r*.json"))
                try
                {
                    var doc = JsonNode.Parse(File.ReadAllText(f)) as JObj;
                    if (doc is null) continue;
                    ((JsonArray)store["revisions"].Require()).Add(OrderAddrEntry(doc));
                }
                catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "address_revision_load"); loadErrors.Add("revision " + f + ": " + swallowedEx.Message); }
    }

    private void LoadAddressRuns(JObj store, JsonArray loadErrors, string dataRoot)
    {
        var runsRoot = Path.Combine(dataRoot, "runs");
        if (!Directory.Exists(runsRoot)) return;
        foreach (var f in Directory.EnumerateFiles(runsRoot, "run.json", SearchOption.AllDirectories))
            try
            {
                var st = JsonNode.Parse(File.ReadAllText(f)) as JObj;
                if (st is null || Str(st["schema"]) != "nf-run/1") continue;
                var oref = st["order_ref"] as JObj;
                var oid = oref is null ? "" : Str(oref["order_id"]);
                if (oid.Length == 0) continue;
                ((JsonArray)store["runs"].Require()).Add(AddressRunEntry(st, oref, oid, dataRoot, f));
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "address_run_load"); loadErrors.Add("run " + f + ": " + swallowedEx.Message); }
    }

    private JObj AddressRunEntry(JObj st, JObj? oref, string oid, string dataRoot, string runFile)
    {
        var chk = _client.Call(CoreOps.op_canonical, new JObj { ["value"] = st.DeepClone() });
        var dirName = new DirectoryInfo(Path.GetDirectoryName(runFile).Require()).Name;
        return new JObj
        {
            ["order_id"] = oid,
            ["revision"] = oref?["revision"]?.DeepClone(),
            ["run_key"] = dirName,
            ["run_dir"] = Path.GetRelativePath(dataRoot, Path.GetDirectoryName(runFile).Require()).Replace('\\', '/'),
            ["run_id"] = Str(st["run_id"]),
            ["plan_digest"] = Str(st["plan_digest"]),
            ["canonical_digest"] = chk.Ok ? Str(chk.Result?["canonical_digest"]) : "",
        };
    }

    private static void LoadAddressExtras(JObj store, JsonArray loadErrors, string dataRoot)
    {
        var extraPath = Path.Combine(dataRoot, "address-store.json");
        if (!File.Exists(extraPath)) return;
        try
        {
            var ex = JsonNode.Parse(File.ReadAllText(extraPath)) as JObj;
            if (ex is not null)
                foreach (var key in new[] { "documents", "modules", "assets", "forbidden" })
                    if (ex[key] is JsonArray a) store[key] = a.DeepClone();
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "address_extra_load"); loadErrors.Add("address-store.json: " + swallowedEx.Message); }
    }

    private static void LoadAddressAliases(JObj store, JsonArray loadErrors, string dataRoot)
    {
        var alPath = Path.Combine(dataRoot, "address-aliases.json");
        if (!File.Exists(alPath)) return;
        try
        {
            var al = JsonNode.Parse(File.ReadAllText(alPath));
            if (al is JsonArray aa) store["aliases"] = aa.DeepClone();
            else if (al is JObj ao && ao["aliases"] is JsonArray aaa) store["aliases"] = aaa.DeepClone();
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "address_alias_load"); loadErrors.Add("address-aliases.json: " + swallowedEx.Message); }
    }


    // ---------------- V6-09 装配参数表：schema 来自 <home>/recipes/<id>.json 的 parameter_schema

    private JsonObject? FindRecipeDoc(string recipeId, out string? loadError)
    {
        loadError = null;
        if (recipeId.Length == 0) return null;
        var home = Path.GetDirectoryName(_root) ?? _root;
        var rdir = Path.Combine(home, "recipes");
        if (!Directory.Exists(rdir)) return null;
        foreach (var f in Directory.EnumerateFiles(rdir, "*.json").OrderBy(x => x))
        {
            try
            {
                var n = JsonNode.Parse(File.ReadAllText(f)) as JsonObject;
                if (n is not null && Str(n["id"]) == recipeId) return n;
            }
            catch (Exception swallowedEx)
            {
                StartupDiag.WriteCrash(swallowedEx, "recipe_load");
                loadError = "recipe " + f + ": " + swallowedEx.Message;
                return null;
            }
        }
        return null;
    }

    /// <summary>A-02/A-03：按订单路径读 doc 后取 ParamsView（页面不再持有 JsonObject）。</summary>
    public CoreResponse ParamsViewAt(string orderPath)
    {
        var read = Read(orderPath);
        if (!read.Ok) return read;
        if (read.Result?["order"] is not JsonObject doc)
            return LockError("NF-ORD-007", CoreUxText.Get("UxCode_ProdOrder_010"), CoreUxText.Get("UxCode_ProdOrder_011"), 1);
        return ParamsView(doc);
    }

    /// <summary>V6-09：order.parameters + recipe.parameter_schema → param-validate + param-table 视图（只读）。</summary>
    public CoreResponse ParamsView(JsonObject doc)
    {
        var recipe = FindRecipeDoc(Str(doc["recipe"]?["id"]), out var recipeError);
        if (recipeError is not null)
            return LockError("NF-ORD-009", CoreUxText.Get("UxCode_ProdOrder_056") + recipeError, CoreUxText.Get("UxCode_ProdOrder_057"), 2);
        if (recipe is null || recipe["parameter_schema"] is not JsonObject schema)
            return new CoreResponse(true, 0, new JsonObject { ["has_schema"] = false }, null);
        var chk = _client.Call(CoreOps.op_param_validate, new JsonObject
        {
            ["schema"] = schema.DeepClone(), ["values"] = doc["parameters"]?.DeepClone() ?? new JsonObject(),
        });
        if (!chk.Ok) return chk;
        var table = _client.Call(CoreOps.op_param_table, new JsonObject { ["recipe"] = recipe.DeepClone() });
        if (!table.Ok) return table;
        return new CoreResponse(true, 0, new JsonObject
        {
            ["has_schema"] = true, ["check"] = chk.Result?.DeepClone(), ["table"] = table.Result?.DeepClone(),
            ["schema_digest"] = chk.Result?["schema_digest"]?.DeepClone(),
            ["state"] = Str(doc["state"]),
        }, null);
    }

    /// <summary>V6-09：按 schema 校验后写 order.parameters（只允许 draft；走 core order-edit）。
    /// 读-校验-写都在订单统一 &lt;id&gt;.lock（nf-file-lock/1）内；expectedRevision/expectedDigest 是调用方读时版本，不符即 NF-ORD-004 零写。</summary>
    public CoreResponse SetParams(string orderId, JObj values, long? expectedRevision = null, string? expectedDigest = null)
    {
        if (!SafeOrderId(orderId)) // SetParams id guard（SR-08：禁止 .. 穿越）
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Get("UxCode_ProdOrder_058"), CoreUxText.Get("UxCode_ProdOrder_059"), 2));
        var path = Path.Combine(_root, orderId + ".json");
        if (!File.Exists(path))
            return new CoreResponse(false, 1, null, new CoreError("NF-ORD-006", CoreUxText.Get("UxCode_ProdOrder_060"), CoreUxText.Get("UxCode_ProdOrder_061"), 1));
        using var locked = OrderFileLock.TryAcquire(_root, orderId, out var busyDetail);
        if (locked is null)
            return LockError("NF-ORD-008", CoreUxText.Format("UxCode_ProdOrder_LockBusyMessage", orderId, busyDetail), CoreUxText.Get("UxCode_ProdOrder_LockBusyFix"), 2);
        if (!File.Exists(path))
            return new CoreResponse(false, 1, null, new CoreError("NF-ORD-006", CoreUxText.Get("UxCode_ProdOrder_060"), CoreUxText.Get("UxCode_ProdOrder_061"), 1));
        JsonObject? doc;
        string raw;
        try { raw = File.ReadAllText(path); doc = JsonNode.Parse(raw) as JsonObject; }
        catch (Exception ex) { return new CoreResponse(false, 2, null, new CoreError("NF-ORD-007", CoreUxText.Get("UxCode_ProdOrder_062") + ex.Message, CoreUxText.Get("UxCode_ProdOrder_007"), 2)); }
        if (doc is null)
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-007", CoreUxText.Get("UxCode_ProdOrder_063"), CoreUxText.Get("UxCode_ProdOrder_007"), 2));
        return SetParamsLocked(path, raw, doc, values, expectedRevision, expectedDigest);
    }

    /// <summary>锁内参数写：基于锁内刚读到的最新 doc；expected 版本不符零写（不调用 order-edit）。</summary>
    private CoreResponse SetParamsLocked(string path, string raw, JObj doc, JObj values, long? expectedRevision, string? expectedDigest)
    {
        if (Str(doc["state"]) != "draft")
            return new CoreResponse(false, 3, null, new CoreError("NF-ORD-002", "state=" + Str(doc["state"]) + CoreUxText.Get("UxCode_ProdOrder_064"), CoreUxText.Get("UxCode_ProdOrder_065"), 3));
        var expected = CheckExpectedParamsVersion(doc, expectedRevision, expectedDigest);
        if (!expected.Ok) return expected;
        var recipe = FindRecipeDoc(Str(doc["recipe"]?["id"]), out var recipeError);
        if (recipeError is not null)
            return LockError("NF-ORD-009", CoreUxText.Get("UxCode_ProdOrder_066") + recipeError, CoreUxText.Get("UxCode_ProdOrder_057"), 2);
        var schema = recipe?["parameter_schema"] as JsonObject;
        var patch = new JObj { ["parameters"] = values.DeepClone() };
        if (schema is not null)
        {
            var chk = _client.Call(CoreOps.op_param_validate, new JsonObject { ["schema"] = schema.DeepClone(), ["values"] = values.DeepClone() });
            if (!chk.Ok) return chk;
            if (chk.Result?["ok"]?.GetValue<bool>() != true)
            {
                var first = chk.Result?["issues"]?[0] as JsonObject;
                return new CoreResponse(false, 1, chk.Result?.DeepClone(),
                    new CoreError(Str(first?["code"]), Str(first?["message"]), Str(first?["fix"]), 1));
            }
            patch["parameter_schema_digest"] = chk.Result?["schema_digest"]?.DeepClone();
        }
        var editReq = new JObj
        {
            ["order"] = doc.DeepClone(), ["patch"] = patch,
            ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["actor"] = "ui",
        };
        if (expectedRevision.HasValue) editReq["expected_revision"] = expectedRevision.Value;
        var edit = _client.Call(CoreOps.op_order_edit, editReq);
        if (!edit.Ok) return edit;
        var order = edit.Result?["order"]?.DeepClone();
        var canon = _client.Call(CoreOps.op_canonical, new JObj { ["value"] = order });
        if (!canon.Ok) return canon;
        var text = Str(canon.Result?["canonical"]);
        if (text.Length == 0)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_ProdOrder_023"), CoreUxText.Get("UxCode_ProdOrder_011"), 4));
        // SR-22 内容复核改为锁内第二道防线；并发写者只要也遵守 <id>.lock 就不会交错，非配合写者改动仍零写报冲突。
        if (!AtomicFile.WriteAllTextIfUnchanged(path, raw, text))
            return LockError("NF-ORD-008", CoreUxText.Get("UxCode_ProdOrder_067"), CoreUxText.Get("UxCode_ProdOrder_068"), 2);
        return edit;
    }

    /// <summary>读时版本 CAS：先比 revision（生命周期版本），再比 order-check canonical_digest（同 revision 内容版本）。</summary>
    private CoreResponse CheckExpectedParamsVersion(JObj doc, long? expectedRevision, string? expectedDigest)
    {
        if (expectedRevision.HasValue)
        {
            var actualRevision = Long(doc["revision"], 0);
            if (actualRevision != expectedRevision.Value)
                return LockError("NF-ORD-004", CoreUxText.Format("UxCode_ProdOrder_RevisionMismatchMessage", expectedRevision.Value, actualRevision), CoreUxText.Get("UxCode_ProdOrder_CasMismatchFix"), 3);
        }
        if (string.IsNullOrEmpty(expectedDigest)) return new CoreResponse(true, 0, null, null);
        var check = _client.Call(CoreOps.op_order_check, new JObj { ["order"] = doc.DeepClone() });
        if (!check.Ok) return check;
        var actualDigest = Str(check.Result?["canonical_digest"]);
        if (string.Equals(expectedDigest, actualDigest, StringComparison.Ordinal)) return new CoreResponse(true, 0, null, null);
        return LockError("NF-ORD-004", CoreUxText.Format("UxCode_ProdOrder_CasMismatchMessage", expectedDigest, actualDigest), CoreUxText.Get("UxCode_ProdOrder_CasMismatchFix"), 3);
    }

    /// <summary>A-03：IOrdersService 的 typed 参数写入口；委托 SetParams（order-edit + canonical + 原子写）。</summary>
    public OrderWriteResult SaveOrderParams(string orderId, IReadOnlyList<OrderParamInput> inputs, long? expectedRevision = null, string? expectedDigest = null)
    {
        var res = SetParams(orderId, OrderParamValues.Build(inputs), expectedRevision, expectedDigest);
        if (res.Ok) return new OrderWriteResult(true, null);
        return new OrderWriteResult(false, new OrderFailure(res.Error?.Code ?? "", res.Error?.Message ?? "", res.Error?.Fix ?? ""));
    }

    // ---------------- V6-10 一键复现包：只读校验 / 导出 / 全新 root 重建（同一 core op，同 digest/报告）

    /// <summary>V6-10：只读校验 nf-repro-bundle/1（BagIt + RO-Crate + nf-repro）；与 CLI bundle verify / core repro-verify 同报告。</summary>
    public CoreResponse VerifyReproBundle(string bundleDir)
    {
        if (string.IsNullOrWhiteSpace(bundleDir))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Get("UxCode_ProdOrder_069"), CoreUxText.Get("UxCode_ProdOrder_070"), 2));
        return _client.Call(CoreOps.op_repro_verify, new JsonObject { ["dir"] = bundleDir.Trim() });
    }

    /// <summary>V6-10：把当前生产单（最新 completed run）打成复现包；outDir 必须为空或不存在（绝不覆盖）。</summary>
    public CoreResponse ExportReproBundle(string orderId, string outDir)
    {
        if (string.IsNullOrWhiteSpace(orderId) || string.IsNullOrWhiteSpace(outDir))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Get("UxCode_ProdOrder_071"), CoreUxText.Get("UxCode_ProdOrder_072"), 2));
        var home = Path.GetDirectoryName(_root) ?? _root;
        return _client.Call(CoreOps.op_repro_export, new JsonObject
        {
            ["root"] = home, ["order_id"] = orderId.Trim(), ["out_dir"] = outDir.Trim(),
            ["run"] = "latest", ["include_inputs"] = true, ["digest_only"] = false,
        });
    }

    /// <summary>V6-10：在全新 root 一键重建并逐输出比对；缺件/不一致由报告 ok=false 表达（不产近似结果）。</summary>
    public CoreResponse RebuildReproBundle(string bundleDir, string outRoot, bool confirmGates)
    {
        if (string.IsNullOrWhiteSpace(bundleDir) || string.IsNullOrWhiteSpace(outRoot))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", CoreUxText.Get("UxCode_ProdOrder_073"), CoreUxText.Get("UxCode_ProdOrder_074"), 2));
        return _client.Call(CoreOps.op_repro_rebuild, new JsonObject
        {
            ["bundle_dir"] = bundleDir.Trim(), ["out"] = outRoot.Trim(), ["confirm_gates"] = confirmGates,
        });
    }

    // ---------------- V6-16 运行锁：show / upgrades / verify / 显式换锁（同一 core op；写换锁经 confirm+reason）

    private string DataRoot => Path.GetDirectoryName(_root) ?? _root;

    private static CoreResponse LockError(string code, string message, string fix, int exit) =>
        new CoreResponse(false, exit, null, new CoreError(code, message, fix, exit));

    private static OrderFailure ToOrderFailure(CoreError? error) =>
        error is null
            ? new OrderFailure("NF-E-005", CoreUxText.Get("UxCode_ProdOrder_075"), "")
            : new OrderFailure(error.Code, error.Message, error.Fix);

    /// <summary>SR-24：损坏与不存在分开——返回 null 时 error 非空表示文件存在但解析失败/顶层非对象。</summary>
    private static JsonObject? ReadJsonObject(string path, out string? error)
    {
        error = null;
        if (!File.Exists(path)) return null;
        try
        {
            var parsed = JsonNode.Parse(File.ReadAllText(path)) as JsonObject;
            if (parsed is null) error = path + CoreUxText.Get("UxCode_ProdOrder_076");
            return parsed;
        }
        catch (Exception ex)
        {
            StartupDiag.WriteCrash(ex, "order_read");
            error = path + CoreUxText.Get("UxCode_ProdOrder_077") + ex.Message;
            return null;
        }
    }

    private static bool SafeOrderId(string id) =>
        !string.IsNullOrWhiteSpace(id) && id.StartsWith("po_", StringComparison.Ordinal) && id.IndexOfAny(new[] { '/', '\\', '.' }) < 0;

    private JsonObject? ReadCatalog() => ReadJsonObject(Path.Combine(DataRoot, "catalog.json"), out _);

    private sealed record CurrentLockState(JsonObject? Lock, string Path, string Source, JsonObject? Order, CoreResponse? Error)
    {
        [MemberNotNullWhen(true, nameof(Lock), nameof(Order))]
        [MemberNotNullWhen(false, nameof(Error))]
        public bool Ok => Error is null;
    }

    private CurrentLockState ResolveCurrentLock(string orderId)
    {
        if (!SafeOrderId(orderId))
            return new CurrentLockState(null, "", "", null, LockError("NF-E-003", CoreUxText.Get("UxCode_ProdOrder_058"), CoreUxText.Get("UxCode_ProdOrder_059"), 2));
        var orderPath = Path.Combine(_root, orderId.Trim() + ".json");
        var order = ReadJsonObject(orderPath, out var orderError);
        if (orderError is not null)
            return new CurrentLockState(null, "", "", null, LockError("NF-ORD-007", CoreUxText.Get("UxCode_ProdOrder_006") + orderError, CoreUxText.Get("UxCode_ProdOrder_007"), 2));
        if (order is null)
            return new CurrentLockState(null, "", "", null, LockError("NF-ORD-006", CoreUxText.Get("UxCode_ProdOrder_004") + orderPath, CoreUxText.Get("UxCode_ProdOrder_078"), 2));
        // 当前锁 = 与当前 order 摘要匹配的显式换锁 head 优先，否则最近一次带 lock.json 的 run（旧锁不重解析最新）
        var canon = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = order.DeepClone() });
        var cd = Str(canon.Result?["digest"]);
        var head = ReadJsonObject(Path.Combine(DataRoot, "locks", orderId.Trim(), "head.json"), out var headError);
        if (headError is not null)
            return new CurrentLockState(null, "", "", order, LockError("NF-LOCK-026", CoreUxText.Get("UxCode_ProdOrder_079") + headError, CoreUxText.Get("UxCode_ProdOrder_080"), 2));
        if (head is not null && Str(head["order_canonical_digest"]) == cd && cd.Length > 0)
        {
            var rel = Str(head["lock_path"]);
            var lp = Path.Combine(DataRoot, rel.Replace('/', Path.DirectorySeparatorChar));
            var hlock = ReadJsonObject(lp, out var hlockError);
            if (hlockError is not null)
                return new CurrentLockState(null, "", "", order, LockError("NF-LOCK-026", CoreUxText.Get("UxCode_ProdOrder_081") + hlockError, CoreUxText.Get("UxCode_ProdOrder_080"), 2));
            if (hlock is not null) return new CurrentLockState(hlock, lp, "changed", order, null);
        }
        var runs = order["runs"] as JsonArray;
        for (var i = (runs?.Count ?? 0) - 1; i >= 0; i--)
        {
            var rd = Str(runs![i]?["run_dir"]);
            if (rd.Length == 0) continue;
            var lp = Path.Combine(DataRoot, (rd + "/lock.json").Replace('/', Path.DirectorySeparatorChar));
            var rlock = ReadJsonObject(lp, out var rlockError);
            if (rlockError is not null)
                return new CurrentLockState(null, "", "", order, LockError("NF-LOCK-026", CoreUxText.Get("UxCode_ProdOrder_082") + rlockError, CoreUxText.Get("UxCode_ProdOrder_083"), 2));
            if (rlock is not null) return new CurrentLockState(rlock, lp, "run", order, null);
        }
        return new CurrentLockState(null, "", "", order, LockError("NF-LOCK-025", CoreUxText.Get("UxCode_ProdOrder_084"), CoreUxText.Get("UxCode_ProdOrder_085"), 1));
    }

    /// <summary>V6-16：显示当前运行锁（lock_digest/packages/能力快照）+ 只读可用升级（advisory；不改旧锁）。</summary>
    public CoreResponse LockShow(string orderId)
    {
        var cur = ResolveCurrentLock(orderId);
        if (!cur.Ok) return cur.Error;
        var result = new JsonObject
        {
            ["lock"] = cur.Lock.DeepClone(),
            ["lock_digest"] = Str(cur.Lock["lock_digest"]),
            ["source"] = cur.Source,
            ["lock_path"] = cur.Path,
        };
        var cat = ReadCatalog();
        if (cat is not null)
        {
            var up = _client.Call(CoreOps.op_run_lock_upgrades, new JsonObject { ["lock"] = cur.Lock.DeepClone(), ["catalog"] = cat.DeepClone() });
            result["upgrades"] = up.Ok ? up.Result?.DeepClone() : new JsonObject { ["ok"] = false };
        }
        return new CoreResponse(true, 0, result, null);
    }

    /// <summary>V6-16：只读校验当前运行锁（digest 复算/规范化/registry/能力契约/catalog 内容解析；缺件/篡改 fail-closed）。</summary>
    public CoreResponse LockVerify(string orderId)
    {
        var cur = ResolveCurrentLock(orderId);
        if (!cur.Ok) return cur.Error;
        var req = new JsonObject
        {
            ["lock"] = cur.Lock.DeepClone(), ["order"] = cur.Order.DeepClone(), ["root"] = DataRoot,
        };
        var cat = ReadCatalog();
        if (cat is not null) req["catalog"] = cat.DeepClone();
        return _client.Call(CoreOps.op_run_lock_verify, req);
    }

    /// <summary>V6-16：只读可用升级（old→new + semver；major/同版本异内容标 incompatible；不改旧锁）。</summary>
    public CoreResponse LockUpgrades(string orderId)
    {
        var cur = ResolveCurrentLock(orderId);
        if (!cur.Ok) return cur.Error;
        var cat = ReadCatalog();
        if (cat is null)
            return LockError("NF-LOCK-014", CoreUxText.Get("UxCode_ProdOrder_086"), CoreUxText.Get("UxCode_ProdOrder_087"), 1);
        return _client.Call(CoreOps.op_run_lock_upgrades, new JsonObject { ["lock"] = cur.Lock.DeepClone(), ["catalog"] = cat.DeepClone() });
    }

    /// <summary>V6-16：显式换锁（按 catalog 升级）。必须勾选确认 + 非空原因；旧锁/旧 run 保留；输出 old→new diff。</summary>
    public CoreResponse LockChangeLatest(string orderId, string reason, string by, bool confirm, string expectedDigest = "")
    {
        if (!confirm)
            return LockError("NF-LOCK-020", CoreUxText.Get("UxCode_ProdOrder_088"), CoreUxText.Get("UxCode_ProdOrder_089"), 3);
        if (string.IsNullOrWhiteSpace(reason))
            return LockError("NF-LOCK-021", CoreUxText.Get("UxCode_ProdOrder_090"), CoreUxText.Get("UxCode_ProdOrder_091"), 3);
        var cur = ResolveCurrentLock(orderId);
        if (!cur.Ok) return cur.Error;
        var cat = ReadCatalog();
        if (cat is null)
            return LockError("NF-LOCK-014", CoreUxText.Get("UxCode_ProdOrder_092"), CoreUxText.Get("UxCode_ProdOrder_087"), 1);
        var at = DateTimeOffset.UtcNow.ToString("O");
        var apply = _client.Call(CoreOps.op_run_lock_apply_upgrades, new JsonObject
        {
            ["lock"] = cur.Lock.DeepClone(), ["catalog"] = cat.DeepClone(), ["order"] = cur.Order.DeepClone(), ["at"] = at,
        });
        if (!apply.Ok) return apply;
        var newLock = apply.Result?["lock"]?.DeepClone();
        if (newLock is null)
            return LockError("NF-LOCK-022", CoreUxText.Get("UxCode_ProdOrder_093"), CoreUxText.Get("UxCode_ProdOrder_094"), 1);
        var req = new JsonObject
        {
            ["root"] = DataRoot, ["order_id"] = orderId.Trim(), ["new_lock"] = newLock,
            ["confirm"] = true, ["reason"] = reason.Trim(), ["by"] = string.IsNullOrWhiteSpace(by) ? "ui" : by.Trim(), ["at"] = at,
        };
        if (!string.IsNullOrWhiteSpace(expectedDigest)) req["expected_lock_digest"] = expectedDigest.Trim();
        return _client.Call(CoreOps.op_run_lock_change, req);
    }

    /// <summary>V6-16：显式换锁到指定 lock.json（order_ref 必须绑定当前订单摘要）；确认与原因在写盘前校验。</summary>
    public CoreResponse LockChangeToLock(string orderId, string lockPath, string reason, string by, bool confirm, string expectedDigest = "")
    {
        if (!confirm)
            return LockError("NF-LOCK-020", CoreUxText.Get("UxCode_ProdOrder_095"), CoreUxText.Get("UxCode_ProdOrder_096"), 3);
        if (string.IsNullOrWhiteSpace(reason))
            return LockError("NF-LOCK-021", CoreUxText.Get("UxCode_ProdOrder_090"), CoreUxText.Get("UxCode_ProdOrder_097"), 3);
        if (string.IsNullOrWhiteSpace(lockPath) || !File.Exists(lockPath))
            return LockError("NF-LOCK-022", CoreUxText.Get("UxCode_ProdOrder_098") + lockPath, CoreUxText.Get("UxCode_ProdOrder_099"), 1);
        var newLock = ReadJsonObject(lockPath, out var lockError);
        if (lockError is not null)
            return LockError("NF-LOCK-022", CoreUxText.Get("UxCode_ProdOrder_100") + lockError, CoreUxText.Get("UxCode_ProdOrder_101"), 1);
        if (newLock is null)
            return LockError("NF-LOCK-022", CoreUxText.Get("UxCode_ProdOrder_102"), CoreUxText.Get("UxCode_ProdOrder_101"), 1);
        var req = new JsonObject
        {
            ["root"] = DataRoot, ["order_id"] = orderId.Trim(), ["new_lock"] = newLock.DeepClone(),
            ["confirm"] = true, ["reason"] = reason.Trim(), ["by"] = string.IsNullOrWhiteSpace(by) ? "ui" : by.Trim(),
            ["at"] = DateTimeOffset.UtcNow.ToString("O"),
        };
        if (!string.IsNullOrWhiteSpace(expectedDigest)) req["expected_lock_digest"] = expectedDigest.Trim();
        return _client.Call(CoreOps.op_run_lock_change, req);
    }

}
/// <summary>订单统一 &lt;id&gt;.lock 的 C# 端：与 Python file_lock.FileLock 共用 nf-file-lock/1 协议
/// （guard 串行、owner lock_id、同机死 PID/lease 回收）。路径 &lt;home&gt;/orders/&lt;id&gt;.lock。</summary>
public sealed class OrderFileLock : IDisposable
{
    public const string LockFormat = "nf-file-lock/1";
    private const double LeaseSeconds = 24 * 3600.0;
    private const double GuardStaleSeconds = 10.0;
    private const double CorruptStaleSeconds = 5.0;
    private readonly string _path;
    private readonly string _guardPath;
    private string? _lockId;

    private OrderFileLock(string path, string lockId)
    {
        _path = path;
        _guardPath = path + ".guard";
        _lockId = lockId;
    }

    public string LockPath => _path;
    public string? LockId => _lockId;

    /// <summary>timeout=0：拿不到（活锁/guard 忙）返回 null 零写；同机死 PID 或过期租约立即回收。</summary>
    public static OrderFileLock? TryAcquire(string ordersDirectory, string orderId, out string busyDetail)
    {
        busyDetail = "";
        var path = Path.Combine(ordersDirectory, orderId + ".lock");
        var guardPath = path + ".guard";
        try
        {
            Directory.CreateDirectory(ordersDirectory);
            if (TryReadLegacyLock(path, out var legacyPid))
            {
                if (IsPidAlive(legacyPid)) { busyDetail = "legacy owner_pid=" + legacyPid; return null; }
                TryDelete(path);
            }
            var guardToken = AcquireGuard(guardPath);
            if (guardToken is null) { busyDetail = "guard busy: " + guardPath; return null; }
            try
            {
                if (File.Exists(path))
                {
                    if (!IsStaleLock(path)) { busyDetail = "lock=" + path; return null; }
                    TryDelete(path);
                }
                var token = Convert.ToHexString(RandomNumberGenerator.GetBytes(16)).ToLowerInvariant();
                var now = NowSeconds();
                var doc = new Dictionary<string, object?>
                {
                    ["format"] = LockFormat, ["lock_id"] = token, ["pid"] = Environment.ProcessId,
                    ["host"] = Environment.MachineName, ["acquired_at"] = now,
                    ["lease_seconds"] = LeaseSeconds, ["expires_at"] = now + LeaseSeconds,
                };
                var bytes = Encoding.UTF8.GetBytes(JsonSerializer.Serialize(doc));
                try
                {
                    using var stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
                    stream.Write(bytes, 0, bytes.Length);
                    stream.Flush(true);
                }
                catch (IOException)
                {
                    busyDetail = "lock=" + path;
                    return null;
                }
                return new OrderFileLock(path, token);
            }
            finally { ReleaseGuard(guardPath, guardToken); }
        }
        catch (Exception ex)
        {
            busyDetail = "lock-error=" + ex.GetType().Name + ": " + ex.Message;
            return null;
        }
    }

    /// <summary>guard 是短命 O_EXCL 文件：只写 token/pid/at，10s 以上陈旧 guard 可回收。</summary>
    private static string? AcquireGuard(string guardPath)
    {
        var deadline = NowSeconds() + 2.0;
        while (true)
        {
            var token = Convert.ToHexString(RandomNumberGenerator.GetBytes(8)).ToLowerInvariant();
            try
            {
                var doc = new Dictionary<string, object?> { ["pid"] = Environment.ProcessId, ["at"] = NowSeconds(), ["token"] = token };
                var bytes = Encoding.UTF8.GetBytes(JsonSerializer.Serialize(doc));
                using var stream = new FileStream(guardPath, FileMode.CreateNew, FileAccess.Write, FileShare.None);
                stream.Write(bytes, 0, bytes.Length);
                stream.Flush(true);
                return token;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                if (TryReclaimStaleGuard(guardPath)) continue;
            }
            if (NowSeconds() >= deadline) return null;
            SpinWait.SpinUntil(() => false, 5);
        }
    }

    private static bool TryReclaimStaleGuard(string guardPath)
    {
        try
        {
            var mtime = File.GetLastWriteTimeUtc(guardPath);
            if ((DateTime.UtcNow - mtime).TotalSeconds <= GuardStaleSeconds) return false;
            var again = File.GetLastWriteTimeUtc(guardPath);
            if (again != mtime) return false;
            return TryDelete(guardPath);
        }
        catch (Exception ex) { StartupDiag.WriteCrash(ex, "order_lock_guard_stale"); return false; }
    }

    private static void ReleaseGuard(string guardPath, string token)
    {
        try
        {
            if (!File.Exists(guardPath)) return;
            using var doc = JsonDocument.Parse(File.ReadAllText(guardPath));
            if (doc.RootElement.ValueKind != JsonValueKind.Object) return;
            if (!doc.RootElement.TryGetProperty("token", out var t) || t.ValueKind != JsonValueKind.String || t.GetString() != token) return;
            TryDelete(guardPath);
        }
        catch (Exception ex) { StartupDiag.WriteCrash(ex, "order_lock_guard_release"); }
    }

    private static bool TryReadLegacyLock(string path, out int pid)
    {
        pid = 0;
        try
        {
            if (!File.Exists(path)) return false;
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return false;
            if (root.TryGetProperty("format", out var fmt) && fmt.ValueKind != JsonValueKind.Null) return false;
            if (!root.TryGetProperty("pid", out var pidEl) || !pidEl.TryGetInt32(out pid)) { pid = 0; return false; }
            return true;
        }
        catch (Exception ex) { StartupDiag.WriteCrash(ex, "order_lock_legacy_read"); return false; }
    }

    private static bool IsStaleLock(string path)
    {
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return CorruptLockStale(path);
            if (!root.TryGetProperty("format", out var fmt) || fmt.ValueKind != JsonValueKind.String || fmt.GetString() != LockFormat) return CorruptLockStale(path);
            if (!root.TryGetProperty("lock_id", out var lid) || lid.ValueKind != JsonValueKind.String || string.IsNullOrEmpty(lid.GetString())) return CorruptLockStale(path);
            if (!root.TryGetProperty("pid", out var pidEl) || !pidEl.TryGetInt32(out var pid)) return CorruptLockStale(path);
            if (!root.TryGetProperty("expires_at", out var expEl) || expEl.ValueKind != JsonValueKind.Number || !expEl.TryGetDouble(out var expires)) return CorruptLockStale(path);
            if (double.IsNaN(expires) || double.IsInfinity(expires)) return CorruptLockStale(path);
            if (expires <= NowSeconds()) return true;
            if (root.TryGetProperty("host", out var hostEl) && hostEl.ValueKind == JsonValueKind.String && string.Equals(hostEl.GetString(), Environment.MachineName, StringComparison.OrdinalIgnoreCase))
                return !IsPidAlive(pid);
            return false;
        }
        catch (Exception ex) { StartupDiag.WriteCrash(ex, "order_lock_read"); return CorruptLockStale(path); }
    }

    private static bool CorruptLockStale(string path)
    {
        try { return (DateTime.UtcNow - File.GetLastWriteTimeUtc(path)).TotalSeconds > CorruptStaleSeconds; }
        catch (Exception ex) { StartupDiag.WriteCrash(ex, "order_lock_mtime"); return false; }
    }

    private static bool IsPidAlive(int pid)
    {
        if (pid <= 0) return false;
        try
        {
            using var process = System.Diagnostics.Process.GetProcessById(pid);
            return !process.HasExited;
        }
        catch (ArgumentException) { return false; }
        catch (InvalidOperationException) { return false; }
        catch (Exception ex) { StartupDiag.WriteCrash(ex, "order_lock_pid"); return true; }
    }

    private static bool OwnsLock(string path, string lockId)
    {
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object) return false;
            if (!root.TryGetProperty("format", out var fmt) || fmt.ValueKind != JsonValueKind.String || fmt.GetString() != LockFormat) return false;
            return root.TryGetProperty("lock_id", out var lid) && lid.ValueKind == JsonValueKind.String && lid.GetString() == lockId;
        }
        catch (Exception ex) { StartupDiag.WriteCrash(ex, "order_lock_owner"); return false; }
    }

    private static bool TryDelete(string path)
    {
        try { File.Delete(path); return !File.Exists(path); }
        catch (Exception ex) { StartupDiag.WriteCrash(ex, "order_lock_delete"); return false; }
    }

    private static double NowSeconds() => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;

    /// <summary>只删 lock_id 属于自己的锁；被回收/替换成别人的锁时零删。</summary>
    public void Dispose()
    {
        var lockId = _lockId;
        _lockId = null;
        if (lockId is null) return;
        var guardToken = AcquireGuard(_guardPath);
        if (guardToken is null) return;
        try
        {
            if (OwnsLock(_path, lockId)) TryDelete(_path);
        }
        finally { ReleaseGuard(_guardPath, guardToken); }
    }
}
