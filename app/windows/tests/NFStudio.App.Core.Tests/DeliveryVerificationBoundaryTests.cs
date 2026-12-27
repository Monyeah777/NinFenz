using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>coverage-gaps：交付包 Verify/Replay 的只读校验边界——manifest schema/格式集、条目计数/名称/长度/哈希、schema2 源快照与 ABI 拒绝。</summary>
internal static class DeliveryVerificationBoundaryTests
{
    private static readonly byte[] Md = Encoding.UTF8.GetBytes("# Report\n\nbody\n");

    private static string Sha(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes));
    private static string Sha(string text) => Sha(Encoding.UTF8.GetBytes(text));

    private static JsonObject ManifestOf(byte[] md, string schema = "nf-delivery/1", string hash = "")
    {
        var sha = Sha(md);
        return new JsonObject
        {
            ["schema"] = schema, ["title"] = "T", ["cover"] = "C",
            ["formats"] = new JsonArray("md"), ["delivered"] = new JsonArray("md"), ["missing"] = new JsonArray(),
            ["files"] = new JsonArray(new JsonObject { ["path"] = "result.md", ["sha256"] = sha.ToLowerInvariant() }),
            ["markdown_sha256"] = sha,
        };
    }

    private static void WritePackage(string path, JsonObject manifest, params (string Name, byte[] Bytes)[] entries)
    {
        using var zip = ZipFile.Open(path, ZipArchiveMode.Create);
        void Add(string name, byte[] bytes)
        {
            var entry = zip.CreateEntry(name);
            using var stream = entry.Open();
            stream.Write(bytes, 0, bytes.Length);
        }
        Add("manifest.json", Encoding.UTF8.GetBytes(manifest.ToJsonString()));
        foreach (var (name, bytes) in entries) Add(name, bytes);
    }

    public static void Run(Action<bool, string> check)
    {
        try { InvalidArchivesFailClosed(check); } catch (Exception ex) { check(false, "delivery.verify invalid archives crashed: " + ex.Message); }
        try { ManifestSchemaAndFormatBoundaries(check); } catch (Exception ex) { check(false, "delivery.verify manifest crashed: " + ex.Message); }
        try { FileEntryBoundaries(check); } catch (Exception ex) { check(false, "delivery.verify entries crashed: " + ex.Message); }
        try { Schema2SourceBoundaries(check); } catch (Exception ex) { check(false, "delivery.verify source crashed: " + ex.Message); }
    }

    private static void InvalidArchivesFailClosed(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("delivery-verify-invalid");
        try
        {
            using var client = CoreNative.CreateForTest(_ => "{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-FAKE\",\"message\":\"unused\",\"fix\":\"\",\"exit\":1}}");
            var svc = new DeliveryService(new ProductionService(client));
            var missing = Path.Combine(home, "missing.zip");
            check(!svc.Verify(missing).Ok, "delivery.verify missing archive rejected");
            var notZip = Path.Combine(home, "plain.zip");
            File.WriteAllText(notZip, "not a zip");
            check(!svc.Verify(notZip).Ok, "delivery.verify non-zip archive rejected");
            var noManifest = Path.Combine(home, "no-manifest.zip");
            using (var zip = ZipFile.Open(noManifest, ZipArchiveMode.Create))
            {
                var e = zip.CreateEntry("result.md");
                using var s = e.Open();
                s.Write(Md, 0, Md.Length);
            }
            check(!svc.Verify(noManifest).Ok, "delivery.verify archive without manifest rejected");
            var badJson = Path.Combine(home, "bad-manifest.zip");
            using (var zip = ZipFile.Open(badJson, ZipArchiveMode.Create))
            {
                var e = zip.CreateEntry("manifest.json");
                using var s = e.Open();
                var bytes = Encoding.UTF8.GetBytes("{bad");
                s.Write(bytes, 0, bytes.Length);
            }
            check(!svc.Verify(badJson).Ok, "delivery.verify corrupt manifest JSON rejected");
            var arrayManifest = Path.Combine(home, "array-manifest.zip");
            using (var zip = ZipFile.Open(arrayManifest, ZipArchiveMode.Create))
            {
                var e = zip.CreateEntry("manifest.json");
                using var s = e.Open();
                var bytes = Encoding.UTF8.GetBytes("[]");
                s.Write(bytes, 0, bytes.Length);
            }
            check(!svc.Verify(arrayManifest).Ok, "delivery.verify non-object manifest rejected");
            var noSchema = Path.Combine(home, "no-schema.zip");
            WritePackage(noSchema, new JsonObject { ["title"] = "T" }, ("result.md", Md));
            check(!svc.Verify(noSchema).Ok, "delivery.verify manifest without schema rejected");
            var numberSchema = Path.Combine(home, "number-schema.zip");
            WritePackage(numberSchema, new JsonObject { ["schema"] = 2 }, ("result.md", Md));
            check(!svc.Verify(numberSchema).Ok, "delivery.verify non-string schema rejected");
            var unknownSchema = Path.Combine(home, "unknown-schema.zip");
            WritePackage(unknownSchema, ManifestOf(Md, "nf-delivery/9"), ("result.md", Md));
            check(!svc.Verify(unknownSchema).Ok, "delivery.verify unknown delivery schema rejected");
            var missingDeclared = ManifestOf(Md);
            missingDeclared["missing"] = new JsonArray("docx");
            var missingZip = Path.Combine(home, "missing-declared.zip");
            WritePackage(missingZip, missingDeclared, ("result.md", Md));
            check(!svc.Verify(missingZip).Ok, "delivery.verify manifest with missing outputs rejected");
            var filesNotArray = ManifestOf(Md);
            filesNotArray["files"] = new JsonObject();
            var filesObjectZip = Path.Combine(home, "files-object.zip");
            WritePackage(filesObjectZip, filesNotArray, ("result.md", Md));
            check(!svc.Verify(filesObjectZip).Ok, "delivery.verify non-array files rejected");
            var pathMissing = ManifestOf(Md);
            pathMissing["files"] = new JsonArray(new JsonObject { ["sha256"] = Sha(Md) });
            var pathMissingZip = Path.Combine(home, "path-missing.zip");
            WritePackage(pathMissingZip, pathMissing, ("result.md", Md));
            check(!svc.Verify(pathMissingZip).Ok, "delivery.verify file entry without path rejected");

            var valid = Path.Combine(home, "valid.zip");
            WritePackage(valid, ManifestOf(Md), ("result.md", Md));
            check(svc.Verify(valid).Ok, "delivery.verify valid md package accepted");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static void ManifestSchemaAndFormatBoundaries(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("delivery-verify-formats");
        try
        {
            var svc = new DeliveryService(new ProductionService(null!));
            void Reject(string name, JsonObject manifest, params (string Name, byte[] Bytes)[] entries)
            {
                var path = Path.Combine(home, name + ".zip");
                WritePackage(path, manifest, entries);
                check(!svc.Verify(path).Ok, "delivery.verify " + name + " rejected");
            }

            var emptyFormats = ManifestOf(Md);
            emptyFormats["formats"] = new JsonArray();
            emptyFormats["delivered"] = new JsonArray();
            emptyFormats["files"] = new JsonArray();
            Reject("no formats", emptyFormats);
            var dupFormats = ManifestOf(Md);
            dupFormats["formats"] = new JsonArray("md", "md");
            dupFormats["delivered"] = new JsonArray("md", "md");
            Reject("duplicate formats", dupFormats, ("result.md", Md));
            var deliveredMismatch = ManifestOf(Md);
            deliveredMismatch["delivered"] = new JsonArray("html");
            Reject("delivered mismatch", deliveredMismatch, ("result.md", Md));
            var unsupported = ManifestOf(Md);
            unsupported["formats"] = new JsonArray("txt");
            unsupported["delivered"] = new JsonArray("txt");
            unsupported["files"] = new JsonArray(new JsonObject { ["path"] = "result.txt", ["sha256"] = Sha(Md) });
            Reject("unsupported format", unsupported, ("result.txt", Md));

            var html = Encoding.UTF8.GetBytes("<p>Report</p>");
            var htmlManifest = new JsonObject
            {
                ["schema"] = "nf-delivery/1", ["title"] = null, ["cover"] = null,
                ["formats"] = new JsonArray("html"), ["delivered"] = new JsonArray("html"), ["missing"] = new JsonArray(),
                ["files"] = new JsonArray(new JsonObject { ["path"] = "result.html", ["sha256"] = Sha(html) }),
            };
            var htmlZip = Path.Combine(home, "html-only.zip");
            WritePackage(htmlZip, htmlManifest, ("result.html", html));
            check(svc.Verify(htmlZip).Ok, "delivery.verify html-only package without markdown accepted; null title/cover degrade to empty");

            var noMarkdownHash = ManifestOf(Md);
            noMarkdownHash.Remove("markdown_sha256");
            var noMdHashZip = Path.Combine(home, "md-without-source-hash.zip");
            WritePackage(noMdHashZip, noMarkdownHash, ("result.md", Md));
            check(svc.Verify(noMdHashZip).Ok, "delivery.verify md package without markdown_sha256 still verifies");
            var noReplay = svc.Replay(noMdHashZip, home, "v");
            check(!noReplay.Ok && noReplay.Message.Length > 0, "delivery.replay package without verified markdown cannot replay");

            var badMarkdownHash = ManifestOf(Md);
            badMarkdownHash["markdown_sha256"] = new string('0', 64);
            var badMdZip = Path.Combine(home, "bad-markdown-hash.zip");
            WritePackage(badMdZip, badMarkdownHash, ("result.md", Md));
            check(!svc.Verify(badMdZip).Ok, "delivery.verify markdown_sha256 mismatch with result.md digest rejected");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static void FileEntryBoundaries(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("delivery-verify-entries");
        try
        {
            var svc = new DeliveryService(new ProductionService(null!));
            void Reject(string name, JsonObject manifest, params (string Name, byte[] Bytes)[] entries)
            {
                var path = Path.Combine(home, name + ".zip");
                WritePackage(path, manifest, entries);
                check(!svc.Verify(path).Ok, "delivery.verify " + name + " rejected");
            }

            var unlistedArchiveEntry = ManifestOf(Md);
            unlistedArchiveEntry["files"] = new JsonArray(new JsonObject { ["path"] = "result.md", ["sha256"] = Sha(Md) });
            Reject("declared file absent from zip", unlistedArchiveEntry, ("filler.txt", Md));

            var caseMismatch = ManifestOf(Md);
            Reject("entry full name case differs", caseMismatch, ("RESULT.MD", Md));

            var empty = ManifestOf(Array.Empty<byte>());
            Reject("zero-length result entry", empty, ("result.md", Array.Empty<byte>()));

            var wrongHash = ManifestOf(Md);
            var wrong = Encoding.UTF8.GetBytes("different bytes");
            Reject("sha256 content mismatch", wrongHash, ("result.md", wrong));

            var unexpectedDeclared = ManifestOf(Md);
            unexpectedDeclared["files"] = new JsonArray(new JsonObject { ["path"] = "result.exe", ["sha256"] = Sha(Md) });
            Reject("manifest declares unexpected format file", unexpectedDeclared, ("result.md", Md));

            var duplicateDeclared = ManifestOf(Md);
            duplicateDeclared["files"] = new JsonArray(new JsonObject { ["path"] = "result.md", ["sha256"] = Sha(Md) }, new JsonObject { ["path"] = "result.md", ["sha256"] = Sha(Md) });
            Reject("manifest declares same path twice", duplicateDeclared, ("result.md", Md));

            var twoFormats = ManifestOf(Md);
            var html = Encoding.UTF8.GetBytes("<p>x</p>");
            twoFormats["formats"] = new JsonArray("md", "html");
            twoFormats["delivered"] = new JsonArray("md", "html");
            var extraFiller = Path.Combine(home, "missing-expected-format.zip");
            WritePackage(extraFiller, twoFormats, ("result.md", Md), ("filler.txt", html));
            check(!svc.Verify(extraFiller).Ok, "delivery.verify missing expected format file rejected even when entry count matches");

            var caseInsensitiveHash = ManifestOf(Md);
            caseInsensitiveHash["files"] = new JsonArray(new JsonObject { ["path"] = "result.md", ["sha256"] = Sha(Md).ToLowerInvariant() });
            var upperZip = Path.Combine(home, "uppercase-hash.zip");
            WritePackage(upperZip, caseInsensitiveHash, ("result.md", Md));
            check(svc.Verify(upperZip).Ok, "delivery.verify compares sha256 case-insensitively");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static void Schema2SourceBoundaries(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("delivery-verify-source");
        try
        {
            using var client = CoreNative.CreateForTest(_ => "{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-FAKE\",\"message\":\"unused\",\"fix\":\"\",\"exit\":1}}");
            var production = new ProductionService(client);
            var svc = new DeliveryService(production);
            var source = new JsonObject
            {
                ["Recipe"] = "workbench-assemble-v2/1", ["Title"] = "T", ["Text"] = "# body", ["Claims"] = "[]", ["Inputs"] = "{}",
                ["PlanDigest"] = new string('a', 64), ["SpecDigest"] = new string('b', 64),
            };
            var sourceBytes = Encoding.UTF8.GetBytes(source.ToJsonString());
            JsonObject Manifest2(string abi = "nf-app-core/1")
            {
                var m = ManifestOf(Md, "nf-delivery/2");
                m["assembly_sha256"] = Sha(sourceBytes);
                m["core_abi"] = abi;
                return m;
            }

            var mismatchAbi = Path.Combine(home, "source-abi-mismatch.zip");
            WritePackage(mismatchAbi, Manifest2("other-abi"), ("result.md", Md), ("assembly.json", sourceBytes));
            check(svc.Verify(mismatchAbi).Ok, "delivery.verify schema2 package with valid source snapshot verifies");
            var abiReplay = svc.Replay(mismatchAbi, home, "v");
            check(!abiReplay.Ok && abiReplay.Message.Length > 0, "delivery.replay schema2 package with different core ABI rejected");

            // 同 ABI 时重放必须经重建核对摘要；核心失败→Rebuild 返回 null→SourceMismatch，不落新包。
            var sameAbi = Path.Combine(home, "source-core-fails.zip");
            WritePackage(sameAbi, Manifest2("nf-app-core/1"), ("result.md", Md), ("assembly.json", sourceBytes));
            var coreFailReplay = svc.Replay(sameAbi, home, "v");
            check(!coreFailReplay.Ok && coreFailReplay.Message.Length > 0 && coreFailReplay.NewPackage is null, "delivery.replay same-ABI source rebuild failure rejected without output");

            var noAssembly = Path.Combine(home, "source-entry-missing.zip");
            WritePackage(noAssembly, Manifest2(), ("result.md", Md));
            check(!svc.Verify(noAssembly).Ok, "delivery.verify schema2 without assembly.json rejected");

            var noMdHash = Manifest2();
            noMdHash.Remove("markdown_sha256");
            var noHashZip = Path.Combine(home, "source-no-md-hash.zip");
            WritePackage(noHashZip, noMdHash, ("result.md", Md), ("assembly.json", sourceBytes));
            check(!svc.Verify(noHashZip).Ok, "delivery.verify schema2 without 64-char markdown_sha256 rejected");

            var blankAbi = Path.Combine(home, "source-blank-abi.zip");
            WritePackage(blankAbi, Manifest2("   "), ("result.md", Md), ("assembly.json", sourceBytes));
            check(!svc.Verify(blankAbi).Ok, "delivery.verify schema2 blank core_abi rejected");

            var badAssemblyHash = Manifest2();
            badAssemblyHash["assembly_sha256"] = new string('f', 64);
            var badAssembly = Path.Combine(home, "source-bad-hash.zip");
            WritePackage(badAssembly, badAssemblyHash, ("result.md", Md), ("assembly.json", sourceBytes));
            check(!svc.Verify(badAssembly).Ok, "delivery.verify schema2 assembly hash mismatch rejected");

            var badSourceRecipe = source.DeepClone().AsObject();
            badSourceRecipe["Recipe"] = "other/version";
            var badRecipeBytes = Encoding.UTF8.GetBytes(badSourceRecipe.ToJsonString());
            var badRecipeManifest = Manifest2();
            badRecipeManifest["assembly_sha256"] = Sha(badRecipeBytes);
            var badRecipeZip = Path.Combine(home, "source-bad-recipe.zip");
            WritePackage(badRecipeZip, badRecipeManifest, ("result.md", Md), ("assembly.json", badRecipeBytes));
            check(!svc.Verify(badRecipeZip).Ok, "delivery.verify schema2 assembly snapshot with foreign recipe version rejected");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }
}