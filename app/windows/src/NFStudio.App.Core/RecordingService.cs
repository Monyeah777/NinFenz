using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>V6-13 录制为做法 Studio 薄控制面：调同一组 core recording-* op；草案在 &lt;home&gt;/recordings。</summary>
public sealed class RecordingService
{
    private readonly CoreNative _client;
    private readonly string _home;

    public RecordingService(CoreNative client, string? home = null)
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
    private static string Err(string code, string message, string fix, int exit = 1) => code + " · " + message + " · fix: " + fix;
    private CoreResponse Fail(string code, string message, string fix, int exit = 1) =>
        new CoreResponse(false, exit, null, new CoreError(code, message, fix, exit));
    private string CanonicalText(JsonNode node)
    {
        var r = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = node.DeepClone() });
        return r.Ok ? S(r.Result?["canonical"]) : "";
    }
    private CoreResponse WriteCanonical(string path, JsonNode node)
    {
        var r = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = node.DeepClone() });
        if (!r.Ok) return r;
        var text = S(r.Result?["canonical"]);
        if (text.Length == 0) return Fail("NF-E-002", CoreUxText.Get("UxCode_CoreB_Recording_001"), CoreUxText.Get("UxCode_CoreB_Recording_002"), 4);
        Directory.CreateDirectory(Path.GetDirectoryName(path).Require());
        AtomicFile.WriteAllText(path, text, new UTF8Encoding(false));
        return new CoreResponse(true, 0, node.DeepClone(), null);
    }
    private static JsonObject? ReadObj(string path)
    {
        try { return JsonNode.Parse(File.ReadAllText(path, new UTF8Encoding(false))) as JsonObject; }
        catch { return null; }
    }
    private string DraftPath(string recordingId) => Path.Combine(_home, "recordings", recordingId + ".json");
    private string ActivePath => Path.Combine(_home, "recordings", "active.json");

    private CoreResponse ShowCore(string recordingId) =>
        _client.Call(CoreOps.op_recording_show, new JsonObject { ["root"] = _home, ["recording_id"] = recordingId });

    public CoreResponse Show(string recordingId) => ShowCore(recordingId);

    /// <summary>当前 active 录制（&lt;home&gt;/recordings/active.json → recording-show）；没有则 Ok=false + null。</summary>
    public CoreResponse Active()
    {
        var doc = ReadObj(ActivePath);
        var id = S(doc?["recording_id"]);
        if (id.Length == 0) return Fail("NF-REC-014", CoreUxText.Get("UxCode_CoreB_Recording_003"), CoreUxText.Get("UxCode_CoreB_Recording_004"));
        return ShowCore(id);
    }

    /// <summary>显式开始录制：基准快照（slots/parameters/recipe.parameter_schema）由 core 写 <home>/recordings/&lt;id&gt;.json。</summary>
    public CoreResponse Start(string? title, string? orderId, string? recipePath,
        IDictionary<string, string>? slots, IDictionary<string, string>? parameters)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["at"] = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ"),
            ["nonce"] = Convert.ToHexString(RandomNumberGenerator.GetBytes(6)).ToLowerInvariant(),
        };
        if (!string.IsNullOrWhiteSpace(title)) req["title"] = title.Trim();
        if (!string.IsNullOrWhiteSpace(orderId))
        {
            var oid = orderId.Trim();
            var op = Path.Combine(_home, "orders", oid + ".json");
            var order = ReadObj(op);
            if (order is null) return Fail("NF-REC-014", CoreUxText.Get("UxCode_CoreB_Recording_005") + oid, CoreUxText.Get("UxCode_CoreB_Recording_006"));
            req["order"] = order.DeepClone();
        }
        if (!string.IsNullOrWhiteSpace(recipePath))
        {
            var recipe = ReadObj(recipePath.Trim().Trim('"'));
            if (recipe is null) return Fail("NF-REC-001", CoreUxText.Get("UxCode_CoreB_Recording_007"), CoreUxText.Get("UxCode_CoreB_Recording_008"));
            req["recipe"] = recipe.DeepClone();
        }
        if (slots is not null && slots.Count > 0)
        {
            var so = new JsonObject();
            foreach (var kv in slots) so[kv.Key] = kv.Value;
            req["slots"] = so;
        }
        if (parameters is not null && parameters.Count > 0)
        {
            var po = new JsonObject();
            foreach (var kv in parameters) po[kv.Key] = kv.Value;
            req["parameters"] = po;
        }
        return _client.Call(CoreOps.op_recording_start, req);
    }

    public CoreResponse Step(string recordingId, string action, JsonObject input, string? label = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["recording_id"] = recordingId, ["action"] = action, ["input"] = input.DeepClone(),
        };
        if (!string.IsNullOrWhiteSpace(label)) req["label"] = label.Trim();
        return _client.Call(CoreOps.op_recording_step, req);
    }

    public CoreResponse Stop(string recordingId) =>
        _client.Call(CoreOps.op_recording_stop, new JsonObject
        {
            ["root"] = _home, ["recording_id"] = recordingId,
            ["at"] = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ"),
        });

    public CoreResponse Cancel(string recordingId) =>
        _client.Call(CoreOps.op_recording_cancel, new JsonObject { ["root"] = _home, ["recording_id"] = recordingId });

    public CoreResponse Decide(string recordingId, int seq, string action, string? label = null,
        JsonNode? value = null, string? format = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["recording_id"] = recordingId, ["seq"] = seq, ["action"] = action,
        };
        if (!string.IsNullOrWhiteSpace(label)) req["label"] = label.Trim();
        if (value is not null) req["value"] = value.DeepClone();
        if (!string.IsNullOrWhiteSpace(format)) req["format"] = format.Trim();
        return _client.Call(CoreOps.op_recording_decide, req);
    }

    public CoreResponse Recompile(string recordingId) =>
        _client.Call(CoreOps.op_recording_recompile, new JsonObject { ["root"] = _home, ["recording_id"] = recordingId });

    public CoreResponse Check(string recordingId) =>
        _client.Call(CoreOps.op_recording_check, new JsonObject { ["root"] = _home, ["recording_id"] = recordingId });

    /// <summary>只读 core recording-replay（从 base_snapshot 干净副本）；把 updated draft 写回 <home>/recordings/&lt;id&gt;.json。</summary>
    public CoreResponse Replay(string recordingId, bool confirm = false)
    {
        var env = _client.Call(CoreOps.op_recording_replay, new JsonObject { ["root"] = _home, ["recording_id"] = recordingId });
        if (!env.Ok) return env;
        var result = env.Result as JsonObject;
        if (result?["draft"] is JsonObject updated)
        {
            // core recording-replay 声明只读（side_effect=none）；C# 侧写回草稿是额外写，必须显式确认。
            if (!confirm)
                return new CoreResponse(false, 3, result?.DeepClone(), new CoreError("NF-E-003",
                    CoreUxText.Get("UxCode_CoreB_Recording_009"),
                    CoreUxText.Get("UxCode_CoreB_Recording_010"), 3));
            var w = WriteCanonical(DraftPath(recordingId), updated);
            if (!w.Ok) return w;
        }
        return new CoreResponse(true, 0, result?.DeepClone(), null);
    }

    /// <summary>显式确认后保存为新 recipe/spec/graph（新 id/version；derived_from{kind=recipe-recording}；旧对象不变）。</summary>
    public CoreResponse Save(string recordingId, bool confirm, string? expectDigest = null)
    {
        var req = new JsonObject { ["root"] = _home, ["recording_id"] = recordingId, ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(expectDigest)) req["expect_digest"] = expectDigest.Trim();
        return _client.Call(CoreOps.op_recording_save, req);
    }
}
