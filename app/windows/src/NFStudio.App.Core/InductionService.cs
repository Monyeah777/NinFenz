using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>V6-12 Studio 样例→做法反推向导：薄控制面，调同一组 core induction-* op；草案在 &lt;home&gt;/inductions。</summary>
public sealed class InductionService
{
    private readonly CoreNative _client;
    private readonly string _home;

    public InductionService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    public string Root => _home;

    private static string S(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return node.ToJsonString(); }
    }
    private static string Sha256Hex(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    private static string Err(string code, string message, string fix, int exit = 1) => code + " · " + message + " · fix: " + fix;
    private CoreResponse Fail(string code, string message, string fix, int exit = 1) =>
        new CoreResponse(false, exit, null, new CoreError(code, message, fix, exit));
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
    private static JsonObject? ReadObj(string path)
    {
        try { return JsonNode.Parse(File.ReadAllText(path, new UTF8Encoding(false))) as JsonObject; }
        catch { return null; }
    }
    private string DraftPath(string inductionId) => Path.Combine(_home, "inductions", inductionId + ".json");
    private CoreResponse WriteCanonical(string path, JsonNode node)
    {
        var r = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = node.DeepClone() });
        if (!r.Ok) return r;
        var text = S(r.Result?["canonical"]);
        if (text.Length == 0) return Fail("NF-E-002", CoreUxText.Get("UxCode_CoreA_Induction_001"), CoreUxText.Get("UxCode_CoreA_Induction_002"), 4);
        Directory.CreateDirectory(Path.GetDirectoryName(path).Require());
        AtomicFile.WriteAllText(path, text, new UTF8Encoding(false));
        return new CoreResponse(true, 0, node.DeepClone(), null);
    }
    private CoreResponse ShowDraft(string inductionId) =>
        _client.Call(CoreOps.op_induction_show, new JsonObject { ["root"] = _home, ["induction_id"] = inductionId });

    /// <summary>读取样张文件：原字节 sha256 作 source_digest，UTF-8 解码作文本；.json→sdir，其余按 Markdown/auto。</summary>
    private CoreResponse SampleFromFile(string path, out JsonObject? sample)
    {
        sample = null;
        if (string.IsNullOrWhiteSpace(path)) return Fail("NF-IND-002", CoreUxText.Get("UxCode_CoreA_Induction_003"), CoreUxText.Get("UxCode_CoreA_Induction_004"));
        if (!File.Exists(path)) return Fail("NF-IND-002", CoreUxText.Get("UxCode_CoreA_Induction_005") + path, CoreUxText.Get("UxCode_CoreA_Induction_006"));
        byte[] bytes;
        try { bytes = File.ReadAllBytes(path); }
        catch (Exception ex) { return Fail("NF-IND-002", CoreUxText.Get("UxCode_CoreA_Induction_007") + path + CoreUxText.Get("UxCode_CoreA_Induction_008") + ex.Message + CoreUxText.Get("UxCode_CoreA_Induction_009"), CoreUxText.Get("UxCode_CoreA_Induction_010")); }
        if (bytes.Length == 0) return Fail("NF-IND-002", CoreUxText.Get("UxCode_CoreA_Induction_011") + path, CoreUxText.Get("UxCode_CoreA_Induction_012"));
        string text;
        try { text = new UTF8Encoding(false, true).GetString(bytes); }
        catch (Exception ex) { return Fail("NF-IND-002", CoreUxText.Get("UxCode_CoreA_Induction_013") + path + CoreUxText.Get("UxCode_CoreA_Induction_008") + ex.Message + CoreUxText.Get("UxCode_CoreA_Induction_009"), CoreUxText.Get("UxCode_CoreA_Induction_014")); }
        var ext = Path.GetExtension(path).ToLowerInvariant();
        var fmt = ext == ".json" ? "sdir" : (ext is ".md" or ".markdown" or ".txt" ? "markdown" : "auto");
        sample = new JsonObject
        {
            ["name"] = Path.GetFileName(path),
            ["format"] = fmt,
            ["text"] = text,
            ["source_digest"] = Sha256Hex(bytes),
            ["path"] = Path.GetFullPath(path),
        };
        return new CoreResponse(true, 0, sample.DeepClone(), null);
    }

    /// <summary>从 1–N 份样张起步：归一 AST + 候选草案；同源重开不覆盖已有决定。</summary>
    public CoreResponse Start(IEnumerable<string> samplePaths, string? title = null)
    {
        var arr = new JsonArray();
        var count = 0;
        foreach (var raw in samplePaths)
        {
            var p = (raw ?? "").Trim().Trim('"');
            if (p.Length == 0) continue;
            var one = SampleFromFile(p, out var sample);
            if (!one.Ok) return one;
            if (sample is null) return Fail("NF-IND-002", CoreUxText.Get("UxCode_CoreA_Induction_015") + p, CoreUxText.Get("UxCode_CoreA_Induction_016"));
            arr.Add(sample.DeepClone());
            count++;
        }
        if (count == 0) return Fail("NF-IND-001", CoreUxText.Get("UxCode_CoreA_Induction_017"), CoreUxText.Get("UxCode_CoreA_Induction_018"));
        var req = new JsonObject { ["samples"] = arr.DeepClone() };
        if (!string.IsNullOrWhiteSpace(title)) req["title"] = title.Trim();
        var made = _client.Call(CoreOps.op_induction_start, req);
        if (!made.Ok) return made;
        var madeResult = made.Result.Require();
        var id = S(made.Result?["id"]);
        if (id.Length == 0) return Fail("NF-IND-012", CoreUxText.Get("UxCode_CoreA_Induction_019"), CoreUxText.Get("UxCode_CoreA_Induction_002"));
        var path = DraftPath(id);
        if (File.Exists(path)) return ShowDraft(id);  // 同源重开草案，不覆盖已有决定
        var w = WriteCanonical(path, madeResult);
        return w.Ok ? new CoreResponse(true, 0, madeResult.DeepClone(), null) : w;
    }

    public CoreResponse Show(string inductionId) => ShowDraft(inductionId);

    private CoreResponse Decide(string inductionId, string cid, string action, JsonObject? proposal = null)
    {
        var d = ShowDraft(inductionId);
        if (!d.Ok) return d;
        var req = new JsonObject { ["draft"] = d.Result.Require().DeepClone(), ["cid"] = cid, ["action"] = action };
        if (proposal is not null) req["proposal"] = proposal.DeepClone();
        var made = _client.Call(CoreOps.op_induction_decide, req);
        if (!made.Ok) return made;
        var madeResult = made.Result.Require();
        var w = WriteCanonical(DraftPath(inductionId), madeResult);
        return w.Ok ? new CoreResponse(true, 0, madeResult.DeepClone(), null) : w;
    }

    public CoreResponse Accept(string inductionId, string cid) => Decide(inductionId, cid, "accept");
    public CoreResponse Reject(string inductionId, string cid) => Decide(inductionId, cid, "reject");
    public CoreResponse Edit(string inductionId, string cid, JsonObject proposal) => Decide(inductionId, cid, "edit", proposal);

    private JsonArray? CurrentSamples(JsonObject draft)
    {
        if (draft["samples"] is not JsonArray samples || samples.Count == 0) return null;
        var arr = new JsonArray();
        foreach (var n in samples)
        {
            if (n is not JsonObject sm) return null;
            var path = S(sm["path"]);
            if (path.Length == 0) return null;  // 无路径快照就不做源重读（core 跳过 stale 重读）
            var dg = "";
            try { if (File.Exists(path)) dg = Sha256Hex(File.ReadAllBytes(path)); } catch { dg = ""; }
            arr.Add(new JsonObject { ["sid"] = S(sm["sid"]), ["source_digest"] = dg });
        }
        return arr;
    }

    public CoreResponse Check(string inductionId, bool fromLibrary = false)
    {
        var d = ShowDraft(inductionId);
        if (!d.Ok) return d;
        var draft = d.Result.Require().AsObject();
        var req = new JsonObject { ["draft"] = draft.DeepClone() };
        var cur = CurrentSamples(draft);
        if (cur is not null) req["current_samples"] = cur.DeepClone();
        if (fromLibrary)
        {
            var tid = S(draft["draft"]?["target"]?["template_id"]);
            var tp = Path.Combine(_home, "templates", tid, "template.md");
            if (tid.Length == 0 || !File.Exists(tp))
                return Fail("NF-IND-011", CoreUxText.Get("UxCode_CoreA_Induction_020") + tp, CoreUxText.Get("UxCode_CoreA_Induction_021"));
            req["template_text"] = File.ReadAllText(tp, new UTF8Encoding(false));
        }
        var env = _client.Call(CoreOps.op_induction_check, req);
        if (!env.Ok) return env;
        var result = env.Result.Require().AsObject();
        if (result["draft"] is JsonObject upd)
        {
            var w = WriteCanonical(DraftPath(inductionId), upd);
            if (!w.Ok) return w;
        }
        return new CoreResponse(true, 0, result.DeepClone(), null);
    }

    public CoreResponse Apply(string inductionId, string? expectDigest = null, bool confirm = true)
    {
        var d = ShowDraft(inductionId);
        if (!d.Ok) return d;
        var draft = d.Result.Require().AsObject();
        var req = new JsonObject { ["root"] = _home, ["draft"] = draft.DeepClone(), ["confirm"] = confirm };
        var cur = CurrentSamples(draft);
        if (cur is not null) req["current_samples"] = cur.DeepClone();
        if (!string.IsNullOrEmpty(expectDigest)) req["expect_digest"] = expectDigest;
        return _client.Call(CoreOps.op_induction_apply, req);
    }
}
