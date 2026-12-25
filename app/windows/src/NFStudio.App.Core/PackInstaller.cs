using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>Pack 安装：先 core pack-verify，再复制；不覆盖同 id。</summary>
public sealed class PackInstaller
{
    private readonly CoreNative _client;

    public PackInstaller(CoreNative client) => _client = client;

    public CoreResponse Install(string source, string root)
    {
        if (!Directory.Exists(source))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "Pack 源目录不存在", "选择 Pack 目录", 2));
        var manifest = Path.Combine(source, "nf-pack.json");
        if (!File.Exists(manifest))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "Pack 缺 nf-pack.json", "选择包含 nf-pack.json 的目录", 2));
        JsonObject obj;
        try
        {
            obj = JsonNode.Parse(File.ReadAllText(manifest)) as JsonObject
                ?? throw new InvalidOperationException("不是 JSON object");
        }
        catch (Exception ex)
        {
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", "nf-pack.json 解析失败：" + ex.Message, "按 schema 修正", 2));
        }
        var id = obj["id"]?.GetValue<string>();
        if (string.IsNullOrWhiteSpace(id))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-002", "Pack 缺 id", "按 schema 修正", 2));
        var target = Path.Combine(root, id);
        if (Directory.Exists(target))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", "Pack 已存在：" + target, "先卸载/换根目录", 2));

        var verified = _client.Call(CoreOps.op_pack_verify, new JsonObject { ["root"] = Path.GetFullPath(source) });
        if (!verified.Ok) return verified;

        Directory.CreateDirectory(root);
        var tmp = Path.Combine(root, ".nf-pack-install-" + Guid.NewGuid().ToString("N"));
        try
        {
            CopyDirectory(source, tmp);
            Directory.Move(tmp, target);
            return new CoreResponse(true, 0, new JsonObject { ["id"] = id, ["path"] = target }, null);
        }
        catch (Exception ex)
        {
            try { if (Directory.Exists(tmp)) Directory.Delete(tmp, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "复制 Pack 失败：" + ex.Message, "检查权限/空间", 2));
        }
    }

    private static void CopyDirectory(string source, string target)
    {
        Directory.CreateDirectory(target);
        foreach (var file in Directory.EnumerateFiles(source, "*", SearchOption.AllDirectories))
        {
            var relative = Path.GetRelativePath(source, file);
            var dest = Path.Combine(target, relative);
            Directory.CreateDirectory(Path.GetDirectoryName(dest).Require());
            File.Copy(file, dest, true);
        }
    }
}
