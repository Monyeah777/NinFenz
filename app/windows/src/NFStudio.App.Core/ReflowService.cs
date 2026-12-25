using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;
using JObj = System.Text.Json.Nodes.JsonObject;

namespace NFStudio.App.Core;

/// <summary>V6-11 Studio 回槽向导：薄控制面，调同一组 core reflow-* op；草案在 &lt;home&gt;/reflows，块快照在 &lt;home&gt;/documents。</summary>
public sealed class ReflowService
{
    private readonly CoreNative _client;
    private readonly string _home;

    public ReflowService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    public string Root => _home;
    private static string S(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return ""; }
    }
    private static string Sha256Hex(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    private string CanonicalText(JsonNode node)
    {
        var r = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = node.DeepClone() });
        return r.Ok ? S(r.Result?["canonical"]) : "";
    }
    private string DigestOf(JsonNode node)
    {
        var t = CanonicalText(node);
        return t.Length == 0 ? "" : Sha256Hex(Encoding.UTF8.GetBytes(t));
    }
    private static bool SafeRel(string p)
    {
        if (p.Length == 0 || p.StartsWith("/") || p.Contains('\\') || p.Contains(':')) return false;
        foreach (var seg in p.Split('/')) if (seg.Length == 0 || seg == "." || seg == "..") return false;
        return true;
    }
    private static JObj? ReadObj(string path)
    {
        try { return JsonNode.Parse(File.ReadAllText(path, new UTF8Encoding(false))) as JObj; }
        catch { return null; }
    }
    private string ReflowPath(string id) => Path.Combine(_home, "reflows", id + ".json");
    private CoreResponse Err(string code, string message, string fix, int exit = 1) =>
        new CoreResponse(false, exit, null, new CoreError(code, message, fix, exit));
    private CoreResponse WriteCanonical(string path, JsonNode node)
    {
        var r = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = node.DeepClone() });
        if (!r.Ok) return r;
        var text = S(r.Result?["canonical"]);
        if (text.Length == 0) return Err("NF-E-002", "canonical 未返回 canonical", "检查核心版本", 4);
        Directory.CreateDirectory(Path.GetDirectoryName(path).Require());
        AtomicFile.WriteAllText(path, text, new UTF8Encoding(false));
        return new CoreResponse(true, 0, node.DeepClone(), null);
    }
    private CoreResponse ShowDraft(string reflowId) =>
        _client.Call(CoreOps.op_reflow_show, new JsonObject { ["root"] = _home, ["reflow_id"] = reflowId });
    private CoreResponse SaveDocument(string docId, JObj document)
    {
        var path = Path.Combine(_home, "documents", docId + ".json");
        if (File.Exists(path))
        {
            var cur = ReadObj(path);
            if (cur is not null && DigestOf(cur) != DigestOf(document))
                return Err("NF-RFL-003", "documents 已有同 id 但内容不同的块文档：" + path, "换一个数据根或修正冲突文档");
            return new CoreResponse(true, 0, document, null);
        }
        return WriteCanonical(path, document);
    }
    private JObj? FindPackRef(JObj order)
    {
        if (order["recipe"] is not JsonObject rr) return null;
        var rid = S(rr["id"]); var rdig = S(rr["digest"]);
        var rdir = Path.Combine(_home, "recipes");
        if (rid.Length == 0 || rdig.Length == 0 || !Directory.Exists(rdir)) return null;
        foreach (var f in Directory.EnumerateFiles(rdir, "*.json").OrderBy(x => x))
        {
            var doc = ReadObj(f);
            if (doc is null || S(doc["id"]) != rid) continue;
            if (DigestOf(doc) != rdig) continue;
            if (doc["refs"] is JsonObject refs && refs["pack"] is JObj pack) return (JObj)pack.DeepClone();
        }
        return null;
    }

    /// <summary>从订单最新 completed run 的真实交付物起步（缺省把 result.md 正文 sdir-import 成块源）。</summary>
    public CoreResponse Start(string orderId, string? runArg = null, string? sdirPath = null)
    {
        if (orderId.Length == 0) return Err("NF-RFL-011", "缺少 order id", "先选择一个已释放并有 completed run 的订单");
        var order = ReadObj(Path.Combine(_home, "orders", orderId + ".json"));
        if (order is null) return Err("NF-RFL-011", "生产单不存在：" + orderId, "检查数据根与 order id");
        var pickErr = PickRun(order, runArg, out var runRef);
        if (pickErr is not null) return pickErr;
        var loadErr = LoadRunArtifact(runRef, out var run, out var prov, out var aname, out var text);
        if (loadErr is not null) return loadErr;
        var docErr = ResolveStartDocument(sdirPath, text, order, aname, out var doc);
        if (docErr is not null) return docErr;
        var docDigest = DigestOf(doc);
        var docId = "doc-" + (docDigest.Length >= 12 ? docDigest[..12] : docDigest);
        var saved = SaveDocument(docId, doc);
        if (!saved.Ok) return saved;
        var req = BuildStartRequest(order, new ReflowStartSource(run, prov, aname, text), doc);
        var made = _client.Call(CoreOps.op_reflow_start, req);
        if (!made.Ok) return made;
        var madeResult = made.Result.Require();
        var id = S(made.Result?["id"]);
        if (id.Length == 0) return Err("NF-RFL-012", "reflow-start 未返回 id", "检查核心版本");
        var path = ReflowPath(id);
        if (File.Exists(path)) return ShowDraft(id);  // 同源重开草案，不覆盖已有决定
        var w = WriteCanonical(path, madeResult);
        return w.Ok ? new CoreResponse(true, 0, madeResult.DeepClone(), null) : w;
    }

    private sealed record ReflowStartSource(JObj Run, JObj Provenance, string ArtifactName, string Text);

    /// <summary>runs 必须非空；缺省/latest 取最后一个，或按 run_id / run_dir / run_dir 末段精确匹配。</summary>
    internal CoreResponse? PickRun(JObj order, string? runArg, out JObj runRef)
    {
        runRef = new JObj();
        var runs = order["runs"] as JsonArray;
        if (runs is null || runs.Count == 0)
            return Err("NF-RFL-001", "订单没有任何 completed run：没有可回槽的已交付源",
                "先 order release + order run --spec ... --inputs ...（带 spec/inputs 才产 result.md + provenance）；无出处样张属 V6-12（未做）");
        JObj? picked = null;
        foreach (var n in runs)
        {
            if (n is not JObj r) continue;
            if (string.IsNullOrEmpty(runArg) || runArg == "latest") { picked = r; continue; }
            if (runArg == S(r["run_id"]) || runArg == S(r["run_dir"]) || runArg == S(r["run_dir"]).Split('/').Last()) picked = r;
        }
        if (picked is null) return Err("NF-RFL-001", "订单里找不到 run=" + runArg, "用 latest 或 order show 看 runs[].run_id");
        runRef = picked;
        return null;
    }

    /// <summary>run_dir / provenance.artifact 必须安全相对路径；交付物须为存在、非空的 UTF-8 文本。</summary>
    private CoreResponse? LoadRunArtifact(JObj runRef, out JObj run, out JObj prov, out string aname, out string text)
    {
        run = new JObj(); prov = new JObj(); aname = ""; text = "";
        var rd = S(runRef["run_dir"]);
        if (!SafeRel(rd)) return Err("NF-RFL-003", "run_dir 不是安全相对路径：" + rd, "检查订单 runs[].run_dir");
        var runDir = Path.Combine(_home, rd.Replace('/', Path.DirectorySeparatorChar));
        var loadedRun = ReadObj(Path.Combine(runDir, "run.json"));
        if (loadedRun is null) return Err("NF-RFL-001", "run.json 不存在：" + runDir, "确认 run 目录与数据根一致");
        run = loadedRun;
        var loadedProv = ReadObj(Path.Combine(runDir, "provenance.json"));
        if (loadedProv is null)
            return Err("NF-RFL-002", "该 run 没有 provenance.json（只有 step artifact 摘要，不能把摘要壳当正文回槽）",
                "用 order run --spec <spec> --inputs <inputs> 真实产出 result.md + provenance.json；无出处样张属 V6-12（未做）");
        prov = loadedProv;
        aname = S(prov["artifact"]);
        if (!SafeRel(aname)) return Err("NF-RFL-003", "provenance.artifact 不是安全相对路径：" + aname, "检查 provenance.artifact");
        var apath = Path.Combine(runDir, aname.Replace('/', Path.DirectorySeparatorChar));
        if (!File.Exists(apath)) return Err("NF-RFL-002", "交付物 " + aname + " 不在 run 目录（只有 step 摘要，不编正文）", "先带 --spec/--inputs 真实 run 产生产物与 provenance");
        try { text = File.ReadAllText(apath, new UTF8Encoding(false, true)); }
        catch (Exception ex) { return Err("NF-RFL-002", "交付物不是 UTF-8 文本：" + ex.Message, "v1 只收回槽可块化文本交付物"); }
        if (text.Length == 0) return Err("NF-RFL-002", "交付物为空，没有可回槽内容", "先真实产生产物");
        return null;
    }

    private CoreResponse? ResolveStartDocument(string? sdirPath, string text, JObj order, string aname, out JObj doc)
    {
        doc = new JObj();
        if (!string.IsNullOrWhiteSpace(sdirPath))
        {
            var parsed = ReadObj(sdirPath!);
            if (parsed is null) return Err("NF-RFL-011", "--sdir 文件不存在或不是 JSON 对象：" + sdirPath, "检查路径");
            if (S(parsed["schema"]) != "nf-sdir/1") return Err("NF-RFL-002", "不支持的块文档 schema=" + S(parsed["schema"]), "只收 nf-sdir/1；IADE 用 CLI 的 --iade-home/--document");
            doc = parsed;
            return null;
        }
        var sdirRes = _client.Call(CoreOps.op_sdir_import, new JObj
        {
            ["markdown"] = text,
            ["created_at"] = S(order["updated_at"]).Length > 0 ? S(order["updated_at"]) : S(order["created_at"]),
            ["source"] = new JObj { ["name"] = aname, ["mime"] = "text/markdown" },
        });
        if (!sdirRes.Ok) return sdirRes;
        if (sdirRes.Result is not JObj sd) return Err("NF-RFL-002", "sdir-import 未返回 nf-sdir/1", "检查核心版本");
        doc = (JObj)sd.DeepClone();
        return null;
    }

    private JObj BuildStartRequest(JObj order, ReflowStartSource source, JObj doc)
    {
        var req = new JObj
        {
            ["order"] = order.DeepClone(), ["run"] = source.Run.DeepClone(), ["provenance"] = source.Provenance.DeepClone(),
            ["artifact_text"] = source.Text, ["document"] = doc.DeepClone(), ["compare_rule"] = "exact_bytes",
        };
        var pack = FindPackRef(order);
        if (pack is not null) req["pack_ref"] = pack;
        return req;
    }

    public CoreResponse Show(string reflowId) => ShowDraft(reflowId);

    public CoreResponse Select(string reflowId, JsonObject selector)
    {
        var d = ShowDraft(reflowId);
        if (!d.Ok) return d;
        var req = new JsonObject { ["blocks"] = d.Result?["source"]?["blocks"]?.DeepClone(), ["selector"] = selector.DeepClone() };
        return _client.Call(CoreOps.op_reflow_select, req);
    }

    public CoreResponse Decide(string reflowId, JsonObject decision, bool append = false)
    {
        var d = ShowDraft(reflowId);
        if (!d.Ok) return d;
        var req = new JsonObject { ["reflow"] = d.Result.Require().DeepClone(), ["decision"] = decision.DeepClone(), ["mode"] = append ? "append" : "replace" };
        var made = _client.Call(CoreOps.op_reflow_decide, req);
        if (!made.Ok) return made;
        var madeResult = made.Result.Require();
        var w = WriteCanonical(ReflowPath(reflowId), madeResult);
        return w.Ok ? new CoreResponse(true, 0, madeResult.DeepClone(), null) : w;
    }

    public CoreResponse DecideRemoveBlock(string reflowId, string blockId)
    {
        var d = ShowDraft(reflowId);
        if (!d.Ok) return d;
        var made = _client.Call(CoreOps.op_reflow_decide, new JsonObject { ["reflow"] = d.Result.Require().DeepClone(), ["remove_block"] = blockId });
        if (!made.Ok) return made;
        var madeResult = made.Result.Require();
        var w = WriteCanonical(ReflowPath(reflowId), madeResult);
        return w.Ok ? new CoreResponse(true, 0, madeResult.DeepClone(), null) : w;
    }

    private JsonObject ContextOf(JsonObject draft)
    {
        var src = draft["source"] as JsonObject ?? new JsonObject();
        var oref = src["order_ref"] as JsonObject ?? new JsonObject();
        var rref = src["run_ref"] as JsonObject ?? new JsonObject();
        var oid = S(oref["order_id"]);
        var order = (JsonObject)(ReadObj(Path.Combine(_home, "orders", oid + ".json")) ?? new JsonObject()).DeepClone();
        JsonObject run = new(); JsonObject prov = new(); string text = "";
        var rd = S(rref["run_dir"]);
        if (SafeRel(rd))
        {
            var runDir = Path.Combine(_home, rd.Replace('/', Path.DirectorySeparatorChar));
            run = (JsonObject)(ReadObj(Path.Combine(runDir, "run.json")) ?? new JsonObject()).DeepClone();
            prov = (JsonObject)(ReadObj(Path.Combine(runDir, "provenance.json")) ?? new JsonObject()).DeepClone();
            var aname = S(prov["artifact"]);
            if (SafeRel(aname))
            {
                var ap = Path.Combine(runDir, aname.Replace('/', Path.DirectorySeparatorChar));
                try { if (File.Exists(ap)) text = File.ReadAllText(ap, new UTF8Encoding(false, true)); } catch { text = ""; }
            }
        }
        var docId = S(src["document_id"]);
        JsonObject doc = new();
        JsonArray? blocks = null;
        if (SafeRel(docId) && !docId.Contains('/'))
        {
            doc = (JsonObject)(ReadObj(Path.Combine(_home, "documents", docId + ".json")) ?? new JsonObject()).DeepClone();
            if (S(src["artifact_kind"]) == "iade-doc")
                blocks = (ReadObj(Path.Combine(_home, "documents", docId + ".blocks.json")))?.DeepClone() as JsonArray;
        }
        var ctx = new JsonObject
        {
            ["order"] = order, ["run"] = run, ["provenance"] = prov,
            ["artifact_text"] = text, ["document"] = doc,
        };
        if (blocks is not null) ctx["iade_blocks"] = blocks;
        return ctx;
    }

    public CoreResponse Check(string reflowId, bool fromLibrary = false)
    {
        var d = ShowDraft(reflowId);
        if (!d.Ok) return d;
        var draft = d.Result.Require().AsObject();
        var req = new JsonObject { ["reflow"] = draft.DeepClone() };
        foreach (var kv in ContextOf(draft)) req[kv.Key] = kv.Value?.DeepClone();
        if (fromLibrary)
        {
            var tid = S(draft["target"]?["template"]?["id"]);
            var tp = Path.Combine(_home, "templates", tid, "template.md");
            if (!File.Exists(tp)) return Err("NF-RFL-011", "库里没有已保存模板：" + tp, "先 apply，再用库模板复核");
            req["template_text"] = File.ReadAllText(tp, new UTF8Encoding(false));
        }
        var env = _client.Call(CoreOps.op_reflow_check, req);
        if (!env.Ok) return env;
        var result = env.Result.Require().AsObject();
        var upd = result["reflow"];
        if (upd is not null)
        {
            var w = WriteCanonical(ReflowPath(reflowId), upd);
            if (!w.Ok) return w;
        }
        return new CoreResponse(true, 0, result.DeepClone(), null);
    }

    public CoreResponse Apply(string reflowId, string? expectDigest = null, bool confirm = true)
    {
        var d = ShowDraft(reflowId);
        if (!d.Ok) return d;
        var draft = d.Result.Require().AsObject();
        var req = new JsonObject { ["root"] = _home, ["reflow"] = draft.DeepClone(), ["confirm"] = confirm };
        foreach (var kv in ContextOf(draft)) req[kv.Key] = kv.Value?.DeepClone();
        if (!string.IsNullOrEmpty(expectDigest)) req["expect_digest"] = expectDigest;
        return _client.Call(CoreOps.op_reflow_apply, req);
    }
}
