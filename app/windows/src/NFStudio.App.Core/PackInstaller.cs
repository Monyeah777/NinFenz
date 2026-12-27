using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>Pack 安装（SR-12）：先把源复制成私有 staging 快照，再对快照 core pack-verify，
/// 验证通过后原子改名落位；不覆盖同 id。验证与安装永远针对同一份快照，源目录事后改动不生效。</summary>
public sealed class PackInstaller
{
    private readonly CoreNative _client;
    private static readonly Regex IdPattern = new("^[a-z][a-z0-9-]{1,63}$", RegexOptions.CultureInvariant);

    public PackInstaller(CoreNative client) => _client = client;

    public CoreResponse Install(string source, string root)
    {
        if (!Directory.Exists(source))
            return Fail("NF-E-004", CoreUxText.Get("UxCode_Pack_SourceDirMissing"), CoreUxText.Get("UxCode_Pack_FixChoosePackDir"), 2);
        var manifest = Path.Combine(source, "nf-pack.json");
        if (!File.Exists(manifest))
            return Fail("NF-E-004", CoreUxText.Get("UxCode_Pack_MissingManifest"), CoreUxText.Get("UxCode_Pack_FixChooseManifestDir"), 2);
        string id;
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(manifest));
            if (doc.RootElement.ValueKind != JsonValueKind.Object)
                throw new InvalidOperationException(CoreUxText.Get("UxCode_Pack_NotJsonObject"));
            id = doc.RootElement.TryGetProperty("id", out var idElement) && idElement.ValueKind == JsonValueKind.String
                ? idElement.GetString() ?? "" : "";
        }
        catch (Exception ex)
        {
            return Fail("NF-E-002", CoreUxText.Format("UxCode_Pack_ParseFailedFormat", ex.Message), CoreUxText.Get("UxCode_Pack_FixSchema"), 2);
        }
        if (string.IsNullOrWhiteSpace(id))
            return Fail("NF-E-002", CoreUxText.Get("UxCode_Pack_MissingId"), CoreUxText.Get("UxCode_Pack_FixSchema"), 2);
        // SR-12 防御：id 成为落位目录名之前先钉死 nf-pack schema 的 id 形状（核心仍会再校验）。
        if (!IdPattern.IsMatch(id))
            return Fail("NF-E-002", CoreUxText.Format("UxCode_Pack_ParseFailedFormat", "invalid pack id: " + id), CoreUxText.Get("UxCode_Pack_FixSchema"), 2);
        var rootFull = Path.GetFullPath(root);
        var target = Path.Combine(rootFull, id);
        if (Directory.Exists(target))
            return Exists(target);

        Directory.CreateDirectory(rootFull);
        var tmp = Path.Combine(rootFull, ".nf-pack-install-" + Guid.NewGuid().ToString("N"));
        try
        {
            CopyDirectory(source, tmp);
            // SR-12：验证的是即将落位的这份 staging 快照，而不是稍后可能变化的源目录。
            var verified = _client.Call(CoreOps.op_pack_verify, new JsonObject { ["root"] = tmp });
            if (!verified.Ok)
            {
                TryDelete(tmp);
                return verified;
            }
            var stagedId = ReadId(Path.Combine(tmp, "nf-pack.json"));
            if (!string.Equals(stagedId, id, StringComparison.Ordinal))
            {
                TryDelete(tmp);
                return Fail("NF-E-002", CoreUxText.Format("UxCode_Pack_ParseFailedFormat", "staged pack id changed during copy"), CoreUxText.Get("UxCode_Pack_FixSchema"), 2);
            }
            // 原子改名：目标已存在时 Directory.Move 失败（不覆盖），并发安装只有一个赢家。
            Directory.Move(tmp, target);
            return new CoreResponse(true, 0, new JsonObject { ["id"] = id, ["path"] = target }, null);
        }
        catch (Exception ex)
        {
            TryDelete(tmp);
            if (Directory.Exists(target)) return Exists(target);
            return Fail("NF-E-004", CoreUxText.Format("UxCode_Pack_CopyFailedFormat", ex.Message), CoreUxText.Get("UxCode_Pack_FixPermissionsSpace"), 2);
        }
    }

    private static CoreResponse Fail(string code, string message, string fix, int exit) =>
        new(false, exit, null, new CoreError(code, message, fix, exit));

    private static CoreResponse Exists(string target) =>
        Fail("NF-E-003", CoreUxText.Format("UxCode_Pack_AlreadyExistsFormat", target), CoreUxText.Get("UxCode_Pack_FixUninstallOrRoot"), 2);

    private static string ReadId(string manifest)
    {
        using var doc = JsonDocument.Parse(File.ReadAllText(manifest));
        return doc.RootElement.ValueKind == JsonValueKind.Object &&
               doc.RootElement.TryGetProperty("id", out var idElement) && idElement.ValueKind == JsonValueKind.String
            ? idElement.GetString() ?? "" : "";
    }

    private static void TryDelete(string path)
    {
        try { if (Directory.Exists(path)) Directory.Delete(path, true); }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    /// <summary>复制为 staging 快照：只接受普通文件/目录，遇到 reparse point（符号链接/junction）直接失败，不跟随。</summary>
    private static void CopyDirectory(string source, string target)
    {
        var sourceFull = Path.GetFullPath(source);
        Directory.CreateDirectory(target);
        var pending = new Stack<(string Src, string Dst)>();
        pending.Push((sourceFull, target));
        while (pending.Count > 0)
        {
            var (srcDir, dstDir) = pending.Pop();
            foreach (var entry in Directory.EnumerateFileSystemEntries(srcDir))
            {
                var relative = Path.GetRelativePath(sourceFull, entry);
                if ((File.GetAttributes(entry) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidOperationException("pack contains a reparse point: " + relative);
                var dst = Path.Combine(dstDir, Path.GetFileName(entry));
                if (Directory.Exists(entry))
                {
                    Directory.CreateDirectory(dst);
                    pending.Push((entry, dst));
                }
                else
                {
                    File.Copy(entry, dst, false);
                }
            }
        }
    }
}
