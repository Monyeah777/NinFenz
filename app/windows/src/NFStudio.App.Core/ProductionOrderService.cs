using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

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
public sealed class ProductionOrderService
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

    public ProductionOrderList List()
    {
        var items = new List<ProductionOrderSummary>();
        var invalid = new List<ProductionOrderIssue>();
        if (!Directory.Exists(_root)) return new ProductionOrderList(items, invalid);
        foreach (var file in Directory.EnumerateFiles(_root, "*.json").OrderBy(f => f, StringComparer.OrdinalIgnoreCase))
        {
            try
            {
                var doc = JsonNode.Parse(File.ReadAllText(file)) as JsonObject
                    ?? throw new InvalidOperationException("顶层不是 JSON object");
                var check = _client.Call("order-check", new JsonObject { ["order"] = doc.DeepClone() });
                if (!check.Ok)
                {
                    invalid.Add(new ProductionOrderIssue(Path.GetFileName(file), check.Error?.Message ?? "order-check 失败"));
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
                    invalid.Add(new ProductionOrderIssue(Path.GetFileName(file), "order-check 没有 summary"));
                    continue;
                }
                items.Add(new ProductionOrderSummary(
                    Str(summary["id"]), Str(summary["title"]), Str(summary["state"]),
                    Long(summary["revision"]), Str(summary["next_action"]),
                    Str(summary["updated_at"]), Str(summary["latest_run"]), file));
            }
            catch (Exception ex)
            {
                invalid.Add(new ProductionOrderIssue(Path.GetFileName(file), ex.Message));
            }
        }
        return new ProductionOrderList(items, invalid);
    }

    /// <summary>读一个生产单：成功时 Result={valid,...order-check..., order:doc}；非法时 Ok=false + NF-ORD-007。</summary>
    public CoreResponse Read(string path)
    {
        if (!File.Exists(path))
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-006", "生产单不存在：" + path, "检查路径/刷新列表", 2));
        JsonObject doc;
        try
        {
            doc = JsonNode.Parse(File.ReadAllText(path)) as JsonObject
                ?? throw new InvalidOperationException("顶层不是 JSON object");
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 1, null, new CoreError("NF-ORD-007", "生产单文件损坏：" + ex.Message, "从备份恢复", 1));
        }
        var check = _client.Call("order-check", new JsonObject { ["order"] = doc.DeepClone() });
        if (!check.Ok) return check;
        if (check.Result?["valid"]?.GetValue<bool>() != true)
        {
            var issue = (check.Result?["issues"] as JsonArray)?.FirstOrDefault();
            return new CoreResponse(false, 1, null, new CoreError("NF-ORD-007", "生产单不变量不合法：" + Str(issue?["message"]), "按 path 修复或从备份恢复", 1));
        }
        var detail = check.Result!.DeepClone() as JsonObject ?? new JsonObject();
        detail["order"] = doc.DeepClone();
        return new CoreResponse(true, 0, detail, null);
    }

    /// <summary>新建空白 draft：order-new → canonical → 同目录临时文件 → File.Move 替换。</summary>
    public CoreResponse CreateDraft(string title)
    {
        if (string.IsNullOrWhiteSpace(title))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", "标题不能为空", "填写生产单标题", 2));
        try { Directory.CreateDirectory(_root); }
        catch (Exception ex)
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "创建 orders 目录失败：" + ex.Message, "检查数据根权限", 2));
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
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "无法生成唯一生产单 id", "稍后重试", 2));
        var at = DateTimeOffset.UtcNow.ToString("O");
        var made = _client.Call("order-new", new JsonObject { ["id"] = id, ["title"] = title, ["at"] = at, ["actor"] = "user" });
        if (!made.Ok) return made;
        var order = made.Result?["order"] as JsonObject;
        if (order is null)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", "order-new 未返回 order", "检查核心版本", 4));
        var canonical = _client.Call("canonical", new JsonObject { ["value"] = order.DeepClone() });
        if (!canonical.Ok) return canonical;
        var text = Str(canonical.Result?["canonical"]);
        if (text.Length == 0)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", "canonical 未返回 canonical", "检查核心版本", 4));
        var path = Path.Combine(_root, id + ".json");
        var temp = Path.Combine(_root, ".nf-order-" + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.WriteAllText(temp, text, new UTF8Encoding(false));
            File.Move(temp, path, true);
        }
        catch (Exception ex)
        {
            try { if (File.Exists(temp)) File.Delete(temp); } catch { }
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "写生产单失败：" + ex.Message, "检查数据根权限", 2));
        }
        var result = made.Result!.DeepClone() as JsonObject ?? new JsonObject();
        result["path"] = path;
        return new CoreResponse(true, 0, result, null);
    }

    /// <summary>V6-02 干跑：生产单 × nf-assembly-plan/2 → 核心 assemble-dry-run（nf-dry-run/1）。
    /// 只读：不建 run、不写产物、不拿锁；失败时返回核心的 NF-DRY-* 错误（带 fix）。</summary>
    public CoreResponse DryRun(string orderPath, string planPath)
    {
        if (!File.Exists(orderPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-006", "生产单不存在：" + orderPath, "检查路径/刷新列表", 2));
        if (string.IsNullOrWhiteSpace(planPath) || !File.Exists(planPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "计划文件不存在：" + planPath, "填写 nf-assembly-plan/2 JSON 的路径", 2));
        JsonObject orderDoc;
        JsonObject planDoc;
        try
        {
            orderDoc = JsonNode.Parse(File.ReadAllText(orderPath)) as JsonObject
                ?? throw new InvalidOperationException("生产单顶层不是 JSON object");
            planDoc = JsonNode.Parse(File.ReadAllText(planPath)) as JsonObject
                ?? throw new InvalidOperationException("计划顶层不是 JSON object");
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 1, null, new CoreError("NF-DRY-006", "干跑输入不是合法 JSON：" + ex.Message, "按 path 修 nf-assembly-plan/2 或生产单文件", 1));
        }
        return _client.Call("assemble-dry-run", new JsonObject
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
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-006", "生产单不存在：" + orderPath, "检查路径/刷新列表", 2));
        JsonObject doc;
        try
        {
            doc = JsonNode.Parse(File.ReadAllText(orderPath)) as JsonObject
                ?? throw new InvalidOperationException("生产单顶层不是 JSON object");
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 1, null, new CoreError("NF-ORD-007", "生产单文件损坏：" + ex.Message, "从备份恢复", 1));
        }
        var runs = doc["runs"] as JsonArray;
        if (runs is null || runs.Count == 0)
            return new CoreResponse(false, 2, null, new CoreError("NF-EXPL-008", "生产单还没有 run 可解释", "先 order run --spec --inputs 生成带 provenance 的 run", 2));
        var rref = runs[^1] as JsonObject;
        var ordersDir = Path.GetDirectoryName(orderPath) ?? "";
        var root = Path.GetDirectoryName(ordersDir) ?? ordersDir;
        var rel = (rref?["run_dir"]?.GetValue<string>() ?? "").Replace('/', Path.DirectorySeparatorChar);
        var runDir = Path.Combine(root, rel);
        var provPath = Path.Combine(runDir, "provenance.json");
        if (!File.Exists(provPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-EXPL-007", "该 run 没有 provenance：" + provPath, "order run 时带 --spec/--inputs 生成 provenance", 2));
        try
        {
            var prov = JsonNode.Parse(File.ReadAllText(provPath)) as JsonObject ?? throw new InvalidOperationException("provenance 顶层不是 object");
            var runState = JsonNode.Parse(File.ReadAllText(Path.Combine(runDir, "run.json"))) as JsonObject ?? throw new InvalidOperationException("run.json 顶层不是 object");
            var payload = new JsonObject { ["provenance"] = prov.DeepClone(), ["order"] = doc.DeepClone(), ["run"] = runState.DeepClone() };
            var planPath = Path.Combine(runDir, "plan.json");
            if (File.Exists(planPath)) payload["plan"] = JsonNode.Parse(File.ReadAllText(planPath))?.DeepClone();
            var artRel = prov["artifact"]?.GetValue<string>() ?? "";
            var artPath = Path.Combine(runDir, artRel.Replace('/', Path.DirectorySeparatorChar));
            if (artRel.Length > 0 && File.Exists(artPath)) payload["artifact"] = File.ReadAllText(artPath);
            if (!string.IsNullOrEmpty(fragmentId)) payload["fragment_id"] = fragmentId;
            return _client.Call("assemble-explain", payload);
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 1, null, new CoreError("NF-EXPL-005", "provenance 读取失败：" + ex.Message, "重新生成 provenance", 1));
        }
    }

    /// <summary>V6-05 可满足性预检：order × plan × inventory 快照 → core order-can-build（nf-can-build/1）。
    /// 只读：不写盘、不拿锁、不建 run；inventoryPath 为空时读数据根的 inventory.json（没有 → verdict=unknown）。</summary>
    public CoreResponse CanBuild(string orderPath, string planPath, string inventoryPath = "")
    {
        if (!File.Exists(orderPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-006", "生产单不存在：" + orderPath, "检查路径/刷新列表", 2));
        if (string.IsNullOrWhiteSpace(planPath) || !File.Exists(planPath))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "计划文件不存在：" + planPath, "填写 nf-assembly-plan/2 JSON 的路径", 2));
        JsonObject orderDoc;
        JsonObject planDoc;
        try
        {
            orderDoc = JsonNode.Parse(File.ReadAllText(orderPath)) as JsonObject
                ?? throw new InvalidOperationException("生产单顶层不是 JSON object");
            planDoc = JsonNode.Parse(File.ReadAllText(planPath)) as JsonObject
                ?? throw new InvalidOperationException("计划顶层不是 JSON object");
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 1, null, new CoreError("NF-CAN-002", "可满足性预检输入不是合法 JSON：" + ex.Message, "按 path 修 nf-assembly-plan/2 或生产单文件", 1));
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
                return new CoreResponse(false, 2, null, new CoreError("NF-CAN-007", "inventory 快照不存在：" + invPath, "填写 nf-can-build-inventory/1 JSON 的路径或留空", 2));
            try
            {
                var invDoc = JsonNode.Parse(File.ReadAllText(invPath)) as JsonObject
                    ?? throw new InvalidOperationException("inventory 顶层不是 JSON object");
                req["inventory"] = invDoc.DeepClone();
            }
            catch (Exception ex)
            {
                return new CoreResponse(false, 1, null, new CoreError("NF-CAN-001", "inventory 快照不是合法 JSON：" + ex.Message, "按 nf-can-build-inventory/1 修快照", 1));
            }
        }
        return _client.Call("order-can-build", req);
    }

    /// <summary>V6-06：样张 markdown + nf-md-spec/1 → core order-from-goal（nf-order-proposal/1）。只读。</summary>
    public CoreResponse GoalProposal(string samplePath, string specPath, string candidatesPath = "")
    {
        var req = new JsonObject();
        if (!string.IsNullOrWhiteSpace(samplePath))
        {
            if (!File.Exists(samplePath))
                return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "样张文件不存在：" + samplePath, "填写目标样张 markdown 的路径", 2));
            req["sample"] = File.ReadAllText(samplePath);
            req["sample_name"] = Path.GetFileName(samplePath);
        }
        if (!string.IsNullOrWhiteSpace(specPath))
        {
            if (!File.Exists(specPath))
                return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "spec 文件不存在：" + specPath, "填写 nf-md-spec/1 JSON 的路径", 2));
            try { req["spec"] = JsonNode.Parse(File.ReadAllText(specPath))?.DeepClone(); }
            catch (Exception ex) { return new CoreResponse(false, 1, null, new CoreError("NF-GOAL-001", "spec 不是合法 JSON：" + ex.Message, "按 nf-md-spec/1 修 spec", 1)); }
        }
        if (!string.IsNullOrWhiteSpace(candidatesPath))
        {
            if (!File.Exists(candidatesPath))
                return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "候选路径文件不存在：" + candidatesPath, "填写候选路径 JSON 数组的路径", 2));
            try { req["candidates"] = JsonNode.Parse(File.ReadAllText(candidatesPath))?.DeepClone(); }
            catch (Exception ex) { return new CoreResponse(false, 1, null, new CoreError("NF-GOAL-001", "候选路径不是合法 JSON：" + ex.Message, "按候选路径数组修", 1)); }
        }
        return _client.Call("order-from-goal", req);
    }

    /// <summary>V6-06：proposal + edits → core order-proposal-edit（新 proposal_digest）。</summary>
    public CoreResponse GoalProposalEdit(JsonObject proposal, JsonArray edits)
    {
        return _client.Call("order-proposal-edit", new JsonObject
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
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "无法生成唯一生产单 id", "稍后重试", 2));
        var req = new JsonObject
        {
            ["proposal"] = proposal.DeepClone(),
            ["id"] = id,
            ["at"] = at ?? DateTimeOffset.UtcNow.ToString("O"),
        };
        if (!string.IsNullOrWhiteSpace(title)) req["title"] = title;
        var made = _client.Call("order-from-proposal", req);
        if (!made.Ok) return made;
        var order = made.Result?["order"] as JsonObject;
        if (order is null)
            return new CoreResponse(false, 4, null, new CoreError("NF-GOAL-007", "order-from-proposal 未返回 order", "检查核心版本", 4));
        var canonical = _client.Call("canonical", new JsonObject { ["value"] = order.DeepClone() });
        if (!canonical.Ok) return canonical;
        var text = Str(canonical.Result?["canonical"]);
        if (text.Length == 0)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", "canonical 未返回 canonical", "检查核心版本", 4));
        var path = Path.Combine(_root, id + ".json");
        var temp = Path.Combine(_root, ".nf-goal-" + Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            Directory.CreateDirectory(_root);
            File.WriteAllText(temp, text, new UTF8Encoding(false));
            File.Move(temp, path, true);
        }
        catch (Exception ex)
        {
            try { if (File.Exists(temp)) File.Delete(temp); } catch { }
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "写生产单失败：" + ex.Message, "检查数据根权限", 2));
        }
        var result = made.Result!.DeepClone() as JsonObject ?? new JsonObject();
        result["path"] = path;
        return new CoreResponse(true, 0, result, null);
    }


    /// <summary>V6-07：只读地址解析 → core address-resolve（nf-address-result/1）。store 由数据根构造。</summary>
    public CoreResponse AddressResolve(string address)
    {
        var store = BuildAddressStore();
        return _client.Call("address-resolve", new JsonObject { ["address"] = address, ["store"] = store });
    }

    private JsonObject OrderAddrEntry(JsonObject doc)
    {
        var chk = _client.Call("order-check", new JsonObject { ["order"] = doc.DeepClone() });
        var ent = new JsonObject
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

    private JsonObject BuildAddressStore()
    {
        var store = new JsonObject
        {
            ["orders"] = new JsonArray(), ["revisions"] = new JsonArray(), ["runs"] = new JsonArray(),
            ["documents"] = new JsonArray(), ["modules"] = new JsonArray(), ["assets"] = new JsonArray(),
            ["aliases"] = new JsonArray(), ["forbidden"] = new JsonArray(),
        };
        var dataRoot = Path.GetDirectoryName(_root) ?? _root;
        try
        {
            if (Directory.Exists(_root))
            {
                foreach (var f in Directory.EnumerateFiles(_root, "*.json").OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
                {
                    try
                    {
                        var doc = JsonNode.Parse(File.ReadAllText(f)) as JsonObject;
                        if (doc is null || Str(doc["schema"]) != "nf-production-order/1") continue;
                        ((JsonArray)store["orders"]!).Add(OrderAddrEntry(doc));
                    }
                    catch { }
                }
                var revRoot = Path.Combine(_root, "revisions");
                if (Directory.Exists(revRoot))
                    foreach (var d in Directory.EnumerateDirectories(revRoot))
                        foreach (var f in Directory.EnumerateFiles(d, "r*.json"))
                            try
                            {
                                var doc = JsonNode.Parse(File.ReadAllText(f)) as JsonObject;
                                if (doc is null) continue;
                                ((JsonArray)store["revisions"]!).Add(OrderAddrEntry(doc));
                            }
                            catch { }
            }
            var runsRoot = Path.Combine(dataRoot, "runs");
            if (Directory.Exists(runsRoot))
                foreach (var f in Directory.EnumerateFiles(runsRoot, "run.json", SearchOption.AllDirectories))
                    try
                    {
                        var st = JsonNode.Parse(File.ReadAllText(f)) as JsonObject;
                        if (st is null || Str(st["schema"]) != "nf-run/1") continue;
                        var oref = st["order_ref"] as JsonObject;
                        var oid = oref is null ? "" : Str(oref["order_id"]);
                        if (oid.Length == 0) continue;
                        var chk = _client.Call("canonical", new JsonObject { ["value"] = st.DeepClone() });
                        var dirName = new DirectoryInfo(Path.GetDirectoryName(f)!).Name;
                        ((JsonArray)store["runs"]!).Add(new JsonObject
                        {
                            ["order_id"] = oid,
                            ["revision"] = oref?["revision"]?.DeepClone(),
                            ["run_key"] = dirName,
                            ["run_dir"] = Path.GetRelativePath(dataRoot, Path.GetDirectoryName(f)!).Replace('\\', '/'),
                            ["run_id"] = Str(st["run_id"]),
                            ["plan_digest"] = Str(st["plan_digest"]),
                            ["canonical_digest"] = chk.Ok ? Str(chk.Result?["canonical_digest"]) : "",
                        });
                    }
                    catch { }
            var extraPath = Path.Combine(dataRoot, "address-store.json");
            if (File.Exists(extraPath))
            {
                try
                {
                    var ex = JsonNode.Parse(File.ReadAllText(extraPath)) as JsonObject;
                    if (ex is not null)
                        foreach (var key in new[] { "documents", "modules", "assets", "forbidden" })
                            if (ex[key] is JsonArray a) store[key] = a.DeepClone();
                }
                catch { }
            }
            var alPath = Path.Combine(dataRoot, "address-aliases.json");
            if (File.Exists(alPath))
            {
                try
                {
                    var al = JsonNode.Parse(File.ReadAllText(alPath));
                    if (al is JsonArray aa) store["aliases"] = aa.DeepClone();
                    else if (al is JsonObject ao && ao["aliases"] is JsonArray aaa) store["aliases"] = aaa.DeepClone();
                }
                catch { }
            }
        }
        catch { }
        return store;
    }


    // ---------------- V6-09 装配参数表：schema 来自 <home>/recipes/<id>.json 的 parameter_schema

    private JsonObject? FindRecipeDoc(string recipeId)
    {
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
            catch { }
        }
        return null;
    }

    /// <summary>V6-09：order.parameters + recipe.parameter_schema → param-validate + param-table 视图（只读）。</summary>
    public CoreResponse ParamsView(JsonObject doc)
    {
        var recipe = FindRecipeDoc(Str(doc["recipe"]?["id"]));
        var schema = recipe?["parameter_schema"] as JsonObject;
        if (schema is null)
            return new CoreResponse(true, 0, new JsonObject { ["has_schema"] = false }, null);
        var chk = _client.Call("param-validate", new JsonObject
        {
            ["schema"] = schema.DeepClone(), ["values"] = doc["parameters"]?.DeepClone() ?? new JsonObject(),
        });
        if (!chk.Ok) return chk;
        var table = _client.Call("param-table", new JsonObject { ["recipe"] = recipe!.DeepClone() });
        if (!table.Ok) return table;
        return new CoreResponse(true, 0, new JsonObject
        {
            ["has_schema"] = true, ["check"] = chk.Result?.DeepClone(), ["table"] = table.Result?.DeepClone(),
            ["schema_digest"] = chk.Result?["schema_digest"]?.DeepClone(),
            ["state"] = Str(doc["state"]),
        }, null);
    }

    /// <summary>V6-09：按 schema 校验后写 order.parameters（只允许 draft；走 core order-edit）。</summary>
    public CoreResponse SetParams(string orderId, JsonObject values)
    {
        var path = Path.Combine(_root, orderId + ".json");
        if (!File.Exists(path))
            return new CoreResponse(false, 1, null, new CoreError("NF-ORD-006", "生产单不存在", "先 order list", 1));
        JsonObject? doc;
        try { doc = JsonNode.Parse(File.ReadAllText(path)) as JsonObject; }
        catch (Exception ex) { return new CoreResponse(false, 2, null, new CoreError("NF-ORD-007", "生产单文件损坏: " + ex.Message, "从备份恢复", 2)); }
        if (doc is null)
            return new CoreResponse(false, 2, null, new CoreError("NF-ORD-007", "生产单文件顶层不是对象", "从备份恢复", 2));
        if (Str(doc["state"]) != "draft")
            return new CoreResponse(false, 3, null, new CoreError("NF-ORD-002", "state=" + Str(doc["state"]) + " 不允许直接改参数；released 后先 revise", "先 revise 再 params set", 3));
        var recipe = FindRecipeDoc(Str(doc["recipe"]?["id"]));
        var schema = recipe?["parameter_schema"] as JsonObject;
        var patch = new JsonObject { ["parameters"] = values.DeepClone() };
        if (schema is not null)
        {
            var chk = _client.Call("param-validate", new JsonObject { ["schema"] = schema.DeepClone(), ["values"] = values.DeepClone() });
            if (!chk.Ok) return chk;
            if (chk.Result?["ok"]?.GetValue<bool>() != true)
            {
                var first = chk.Result?["issues"]?[0] as JsonObject;
                return new CoreResponse(false, 1, chk.Result?.DeepClone(),
                    new CoreError(Str(first?["code"]), Str(first?["message"]), Str(first?["fix"]), 1));
            }
            patch["parameter_schema_digest"] = chk.Result?["schema_digest"]?.DeepClone();
        }
        var edit = _client.Call("order-edit", new JsonObject
        {
            ["order"] = doc.DeepClone(), ["patch"] = patch,
            ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["actor"] = "ui",
        });
        if (!edit.Ok) return edit;
        var order = edit.Result?["order"]?.DeepClone();
        var canon = _client.Call("canonical", new JsonObject { ["value"] = order });
        if (!canon.Ok) return canon;
        var text = Str(canon.Result?["canonical"]);
        if (text.Length == 0)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", "canonical 未返回 canonical", "检查核心版本", 4));
        File.WriteAllText(path, text, new UTF8Encoding(false));
        return edit;
    }

    // ---------------- V6-10 一键复现包：只读校验 / 导出 / 全新 root 重建（同一 core op，同 digest/报告）

    /// <summary>V6-10：只读校验 nf-repro-bundle/1（BagIt + RO-Crate + nf-repro）；与 CLI bundle verify / core repro-verify 同报告。</summary>
    public CoreResponse VerifyReproBundle(string bundleDir)
    {
        if (string.IsNullOrWhiteSpace(bundleDir))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", "复现包目录为空", "填写 BagIt 复现包目录（含 bagit.txt 与 data/）", 2));
        return _client.Call("repro-verify", new JsonObject { ["dir"] = bundleDir.Trim() });
    }

    /// <summary>V6-10：把当前生产单（最新 completed run）打成复现包；outDir 必须为空或不存在（绝不覆盖）。</summary>
    public CoreResponse ExportReproBundle(string orderId, string outDir)
    {
        if (string.IsNullOrWhiteSpace(orderId) || string.IsNullOrWhiteSpace(outDir))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", "导出需要生产单 id 与输出目录", "填写输出目录后重试", 2));
        var home = Path.GetDirectoryName(_root) ?? _root;
        return _client.Call("repro-export", new JsonObject
        {
            ["root"] = home, ["order_id"] = orderId.Trim(), ["out_dir"] = outDir.Trim(),
            ["run"] = "latest", ["include_inputs"] = true, ["digest_only"] = false,
        });
    }

    /// <summary>V6-10：在全新 root 一键重建并逐输出比对；缺件/不一致由报告 ok=false 表达（不产近似结果）。</summary>
    public CoreResponse RebuildReproBundle(string bundleDir, string outRoot, bool confirmGates)
    {
        if (string.IsNullOrWhiteSpace(bundleDir) || string.IsNullOrWhiteSpace(outRoot))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", "重建需要复现包目录与全新 root", "填写复现包目录与全新 root 后重试", 2));
        return _client.Call("repro-rebuild", new JsonObject
        {
            ["bundle_dir"] = bundleDir.Trim(), ["out"] = outRoot.Trim(), ["confirm_gates"] = confirmGates,
        });
    }

}
