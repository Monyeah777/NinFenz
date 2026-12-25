using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using CoreNative = NFStudio.CoreClient.CoreClient;
using CoreResponse = NFStudio.CoreClient.CoreResponse;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04：ReflowService 真实行为测试——真核心 reflow-*/sdir-import/canonical，临时 home 隔离。</summary>
internal static class ReflowServiceTests
{
    private const string OrderId = ReflowFixtureData.OrderId;
    private const string RunId = ReflowFixtureData.RunId;
    private const string ArtifactDigest = "5c5b18342d3304095459cef33c11de07c328c0548228df4ee7b28b1f0f676143";

    private static JsonObject Obj(string json) => JsonNode.Parse(json)!.AsObject();
    private static JsonObject Order() => Obj(ReflowFixtureData.Order);
    private static JsonObject Run() => Obj(ReflowFixtureData.Run);
    private static JsonObject Prov() => Obj(ReflowFixtureData.Provenance);
    private static JsonObject Recipe() => Obj(ReflowFixtureData.Recipe);

    private static string Str(JsonNode? n) => n?.GetValue<string>() ?? "";
    private static int IntOf(JsonNode? n) => n?.GetValue<int>() ?? -1;
    private static bool BoolOf(JsonNode? n) => n?.GetValue<bool>() ?? false;
    private static string Sha(string text) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(text))).ToLowerInvariant();

    private static string PathOf(string home, params string[] rel)
    {
        var p = home;
        foreach (var r in rel) p = System.IO.Path.Combine(p, r);
        return p;
    }

    private static string RunFile(string home, string name) =>
        PathOf(home, "runs", "po_reflow-0001", "r1-01", name);

    /// <summary>把真 CLI 生成的来源夹具（order/run/provenance/result.md/recipe）落到临时 home。</summary>
    private static void Seed(string home)
    {
        CoreTestSupport.WriteText(PathOf(home, "orders", OrderId + ".json"), ReflowFixtureData.Order);
        CoreTestSupport.WriteText(RunFile(home, "run.json"), ReflowFixtureData.Run);
        CoreTestSupport.WriteText(RunFile(home, "provenance.json"), ReflowFixtureData.Provenance);
        CoreTestSupport.WriteText(RunFile(home, "result.md"), ReflowFixtureData.ResultMd);
        CoreTestSupport.WriteText(PathOf(home, "recipes", "rcp-reflow-demo.json"), ReflowFixtureData.Recipe);
    }

    private static string BlockId(JsonObject draft, string text)
    {
        foreach (var n in draft["source"]!["blocks"]!.AsArray())
            if (n is JsonObject b && Str(b["text"]) == text) return Str(b["block_id"]);
        throw new InvalidOperationException("block not found: " + text);
    }

    private static JsonObject FixedDecision(string blockId) =>
        new() { ["role"] = "fixed", ["block_id"] = blockId, ["fixed"] = new JsonObject() };

    private static JsonObject SlotDecision(string blockId, string name) =>
        new() { ["role"] = "slot", ["block_id"] = blockId, ["slot"] = new JsonObject { ["name"] = name } };

    private static JsonObject RangeDecision(string blockId, int start, int end) =>
        new() { ["role"] = "fixed", ["selector"] = new JsonObject { ["kind"] = "range", ["block_id"] = blockId, ["start"] = start, ["end"] = end } };

    private static JsonObject RuleDecision(string blockId) =>
        new()
        {
            ["role"] = "rule", ["block_id"] = blockId,
            ["rule"] = new JsonObject
            {
                ["landing"] = "slot_constraint", ["applies_to"] = "SLT-03", ["severity"] = "error",
                ["constraint"] = new JsonObject { ["op"] = "non_empty" },
            },
        };

    private static JsonObject AssetDecision(string blockId) =>
        new()
        {
            ["role"] = "asset", ["block_id"] = blockId,
            ["asset"] = new JsonObject { ["kind"] = "quote", ["name"] = "品牌口号", ["license"] = "", ["source_label"] = "演示交付物" },
        };

    private static string FrozenDigest(CoreNative client, JsonObject order)
    {
        var frozen = new JsonObject
        {
            ["inputs"] = order["inputs"]?.DeepClone(),
            ["recipe"] = order["recipe"]?.DeepClone(),
            ["parameters"] = order["parameters"]?.DeepClone(),
            ["targets"] = order["targets"]?.DeepClone(),
            ["gates"] = order["gates"]?.DeepClone(),
        };
        return CoreTestSupport.CanonicalDigest(client, frozen);
    }

    private static bool HasIssue(JsonObject? report, string code) =>
        report?["issues"] is JsonArray a && a.Any(i => Str(i?["code"]) == code);

    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "g04.reflow native core load: " + loadErr);
            RunWithoutCore(check);
            return;
        }
        RunWithoutCore(check);
        RunWithCore(check, client);
    }

    // ------------------------------------------------------------------ 不需要原生核心也能验证的输入边界/失败分支
    private static void RunWithoutCore(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("reflow-bare");
        try
        {
            var svc = new ReflowService(null!, home);
            check(svc.Root == home, "g04.reflow Root explicit home");
            check(new ReflowService(null!).Root == HomePaths.DataHome(), "g04.reflow Root defaults to HomePaths.DataHome()");

            var empty = svc.Start("");
            check(!empty.Ok && empty.Error?.Code == "NF-RFL-011" && empty.Exit == 1 && empty.Result is null
                && (empty.Error?.Message.Contains("缺少 order id") ?? false), "g04.reflow empty order id rejected");
            var missing = svc.Start("po_missing-01");
            check(!missing.Ok && missing.Error?.Code == "NF-RFL-011" && (missing.Error?.Message.Contains("po_missing-01") ?? false),
                "g04.reflow missing order rejected");
            CoreTestSupport.WriteText(PathOf(home, "orders", "po_bad-01.json"), "{bad");
            check(svc.Start("po_bad-01").Error?.Code == "NF-RFL-011", "g04.reflow corrupt order json rejected");
            CoreTestSupport.WriteText(PathOf(home, "orders", "po_arr-01.json"), "[1,2]");
            check(svc.Start("po_arr-01").Error?.Code == "NF-RFL-011", "g04.reflow non-object order json rejected");

            CoreTestSupport.WriteJson(PathOf(home, "orders", "po_norun-01.json"), new JsonObject { ["id"] = "po_norun-01" });
            var norun = svc.Start("po_norun-01");
            check(!norun.Ok && norun.Error?.Code == "NF-RFL-001" && (norun.Error?.Message.Contains("completed run") ?? false),
                "g04.reflow order without runs rejected");
            CoreTestSupport.WriteJson(PathOf(home, "orders", "po_runstr-01.json"),
                new JsonObject { ["id"] = "po_runstr-01", ["runs"] = "nope" });
            check(svc.Start("po_runstr-01").Error?.Code == "NF-RFL-001", "g04.reflow runs non-array rejected");
            CoreTestSupport.WriteJson(PathOf(home, "orders", "po_runempty-01.json"),
                new JsonObject { ["id"] = "po_runempty-01", ["runs"] = new JsonArray() });
            check(svc.Start("po_runempty-01").Error?.Code == "NF-RFL-001", "g04.reflow runs empty rejected");
            CoreTestSupport.WriteJson(PathOf(home, "orders", "po_runjunk-01.json"),
                new JsonObject { ["id"] = "po_runjunk-01", ["runs"] = JsonNode.Parse("[1,\"x\",null]") });
            var junk = svc.Start("po_runjunk-01");
            check(!junk.Ok && junk.Error?.Code == "NF-RFL-001" && (junk.Error?.Message.Contains("找不到 run") ?? false),
                "g04.reflow non-object runs skipped, no run found");
        }
        finally { CoreTestSupport.TryDelete(home); }

        // SafeRel 的每个拒绝分支（空/绝对/反斜杠/冒号/空段/./..），都走真实 Start 校验
        var unsafeDirs = new[] { "", "/abs", "a\\b", "a:b", "a//b", "a/./b", "a/../b", ".", ".." };
        foreach (var rd in unsafeDirs)
        {
            var h = CoreTestSupport.NewHome("reflow-saferel");
            try
            {
                var order = new JsonObject
                {
                    ["id"] = "po_run-01",
                    ["runs"] = new JsonArray(new JsonObject { ["run_id"] = "r", ["run_dir"] = rd }),
                };
                CoreTestSupport.WriteJson(PathOf(h, "orders", "po_run-01.json"), order);
                var r = new ReflowService(null!, h).Start("po_run-01");
                check(!r.Ok && r.Error?.Code == "NF-RFL-003" && (r.Error?.Message.Contains("run_dir") ?? false),
                    "g04.reflow unsafe run_dir rejected [" + rd + "]");
            }
            finally { CoreTestSupport.TryDelete(h); }
        }

        var hnum = CoreTestSupport.NewHome("reflow-numrun");
        try
        {
            var order = new JsonObject
            {
                ["id"] = "po_run-01",
                ["runs"] = new JsonArray(new JsonObject { ["run_id"] = "r", ["run_dir"] = 123 }),
            };
            CoreTestSupport.WriteJson(PathOf(hnum, "orders", "po_run-01.json"), order);
            var r = new ReflowService(null!, hnum).Start("po_run-01");
            check(!r.Ok && r.Error?.Code == "NF-RFL-003", "g04.reflow non-string run_dir treated as unsafe");
        }
        finally { CoreTestSupport.TryDelete(hnum); }

        // 安全相对路径后：run.json/provenance/artifact 逐层失败
        var hd = CoreTestSupport.NewHome("reflow-deep");
        try
        {
            var order = new JsonObject
            {
                ["id"] = "po_run-01",
                ["runs"] = new JsonArray(new JsonObject { ["run_id"] = "r", ["run_dir"] = "runs/r1" }),
            };
            CoreTestSupport.WriteText(PathOf(hd, "orders", "po_run-01.json"), order.ToJsonString());
            var svc = new ReflowService(null!, hd);
            var noRun = svc.Start("po_run-01");
            check(!noRun.Ok && noRun.Error?.Code == "NF-RFL-001" && (noRun.Error?.Message.Contains("run.json 不存在") ?? false),
                "g04.reflow missing run.json rejected");
            CoreTestSupport.WriteText(PathOf(hd, "runs", "r1", "run.json"), "{}");
            var noProv = svc.Start("po_run-01");
            check(!noProv.Ok && noProv.Error?.Code == "NF-RFL-002" && (noProv.Error?.Message.Contains("provenance") ?? false),
                "g04.reflow missing provenance.json rejected");
            var provPath = PathOf(hd, "runs", "r1", "provenance.json");
            CoreTestSupport.WriteText(provPath, "{\"artifact\":\"\"}");
            check(svc.Start("po_run-01").Error?.Code == "NF-RFL-003", "g04.reflow empty provenance.artifact rejected");
            CoreTestSupport.WriteText(provPath, "{\"artifact\":\"/abs/result.md\"}");
            check(svc.Start("po_run-01").Error?.Code == "NF-RFL-003", "g04.reflow absolute provenance.artifact rejected");
            CoreTestSupport.WriteText(provPath, "{\"artifact\":\"../escape.md\"}");
            check(svc.Start("po_run-01").Error?.Code == "NF-RFL-003", "g04.reflow parent provenance.artifact rejected");
            CoreTestSupport.WriteText(provPath, "{\"artifact\":\"a\\\\b.md\"}");
            check(svc.Start("po_run-01").Error?.Code == "NF-RFL-003", "g04.reflow backslash provenance.artifact rejected");
            CoreTestSupport.WriteText(provPath, "{\"artifact\":3}");
            check(svc.Start("po_run-01").Error?.Code == "NF-RFL-003", "g04.reflow non-string provenance.artifact treated unsafe");
            CoreTestSupport.WriteText(provPath, "{\"artifact\":\"result.md\"}");
            var missingArt = svc.Start("po_run-01");
            check(!missingArt.Ok && missingArt.Error?.Code == "NF-RFL-002" && (missingArt.Error?.Message.Contains("result.md") ?? false),
                "g04.reflow missing artifact rejected");
            File.WriteAllBytes(PathOf(hd, "runs", "r1", "result.md"), new byte[] { 0xC3, 0x28, 0xFF });
            var notUtf8 = svc.Start("po_run-01");
            check(!notUtf8.Ok && notUtf8.Error?.Code == "NF-RFL-002" && (notUtf8.Error?.Message.Contains("UTF-8") ?? false),
                "g04.reflow non-UTF8 artifact rejected");
            File.WriteAllBytes(PathOf(hd, "runs", "r1", "result.md"), Array.Empty<byte>());
            var emptyArt = svc.Start("po_run-01");
            check(!emptyArt.Ok && emptyArt.Error?.Code == "NF-RFL-002" && (emptyArt.Error?.Message.Contains("为空") ?? false),
                "g04.reflow empty artifact rejected");
        }
        finally { CoreTestSupport.TryDelete(hd); }

        // 显式 --sdir 的前置校验（无需核心即可拒绝）
        var hs = CoreTestSupport.NewHome("reflow-sdir-pre");
        try
        {
            Seed(hs);
            var svc = new ReflowService(null!, hs);
            var notJson = PathOf(hs, "sdir-bad.json");
            CoreTestSupport.WriteText(notJson, "not json");
            var r1 = svc.Start(OrderId, null, notJson);
            check(!r1.Ok && r1.Error?.Code == "NF-RFL-011" && (r1.Error?.Message.Contains("--sdir") ?? false),
                "g04.reflow sdir non-JSON rejected");
            CoreTestSupport.WriteText(notJson, "[]");
            check(svc.Start(OrderId, null, notJson).Error?.Code == "NF-RFL-011", "g04.reflow sdir array rejected");
            var wrongSchema = PathOf(hs, "sdir-wrong.json");
            CoreTestSupport.WriteText(wrongSchema, "{\"schema\":\"nf-other/1\"}");
            var r2 = svc.Start(OrderId, null, wrongSchema);
            check(!r2.Ok && r2.Error?.Code == "NF-RFL-002" && (r2.Error?.Message.Contains("nf-other/1") ?? false),
                "g04.reflow sdir wrong schema rejected");
            CoreTestSupport.WriteText(wrongSchema, "{\"schema\":123}");
            var r3 = svc.Start(OrderId, null, wrongSchema);
            check(!r3.Ok && r3.Error?.Code == "NF-RFL-002", "g04.reflow sdir non-string schema rejected");
        }
        finally { CoreTestSupport.TryDelete(hs); }
    }

    private static void RunWithCore(Action<bool, string> check, CoreNative client)
    {
        StartHappyAndVariants(check, client);
        StartSourceErrors(check, client);
        StartSdirVariants(check, client);
        StartPackRefBranches(check, client);
        DocumentConflictBranches(check, client);
        SelectDecideRemove(check, client);
        VerifiedCheckApplyLibrary(check, client);
        ContextBranches(check, client);
    }

    private static void StartHappyAndVariants(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("reflow-happy");
        try
        {
            Seed(home);
            var svc = new ReflowService(client, home);
            var made = svc.Start(OrderId);
            check(made.Ok, "g04.reflow Start ok [" + made.Error?.Code + " " + made.Error?.Message + "]");
            if (made.Result is not JsonObject draft) return;
            check(Str(draft["schema"]) == "nf-recipe-reflow/1", "g04.reflow Start schema nf-recipe-reflow/1");
            var id = Str(draft["id"]);
            check(id.Length == 20 && id.StartsWith("rfl_", StringComparison.Ordinal), "g04.reflow draft id is rfl_<16 hex>");
            check(Str(draft["state"]) == "draft", "g04.reflow draft state draft");
            var src = draft["source"]!.AsObject();
            check(Str(src["artifact_kind"]) == "nf-sdir", "g04.reflow auto sdir-import artifact_kind nf-sdir");
            check(Str(src["artifact_digest"]) == ArtifactDigest, "g04.reflow artifact_digest equals result.md sha256");
            check(Str(src["order_ref"]?["order_id"]) == OrderId, "g04.reflow source order_ref.order_id");
            check(Str(src["run_ref"]?["run_id"]) == RunId, "g04.reflow source run_ref.run_id");
            check(Str(src["run_ref"]?["run_dir"]) == "runs/po_reflow-0001/r1-01", "g04.reflow source run_ref.run_dir");
            var docId = Str(src["document_id"]);
            check(docId.StartsWith("doc-", StringComparison.Ordinal) && docId.Length == 16, "g04.reflow source document_id doc-<12 hex>");
            check(Str(src["pack_ref"]?["id"]) == "demo-pack" && Str(src["pack_ref"]?["tree"]).Length == 64,
                "g04.reflow pack_ref found via recipes id+canonical digest");
            var blocks = src["blocks"] as JsonArray;
            check(blocks?.Count == 7, "g04.reflow seven source blocks");
            check(blocks is not null && blocks.All(b => b?["anchor"] is JsonObject), "g04.reflow every source block anchored to artifact");
            check(blocks is not null && blocks.Select(b => Str(b?["text"])).SequenceEqual(new[]
            {
                "开场", "法师", "塔", "正文", "正文内容。", "正文不得为空。", "品牌口号：以证据说话。",
            }), "g04.reflow block texts follow artifact order");

            var rp = PathOf(home, "reflows", id + ".json");
            check(File.Exists(rp), "g04.reflow draft written to home/reflows/<id>.json");
            var rpText = File.ReadAllText(rp, new UTF8Encoding(false));
            check(!rpText.Contains('\n') && Str(JsonNode.Parse(rpText)?["id"]) == id, "g04.reflow draft saved as canonical single-line JSON");
            var dp = PathOf(home, "documents", docId + ".json");
            check(File.Exists(dp), "g04.reflow block document written to home/documents/<id>.json");
            var dpObj = JsonNode.Parse(File.ReadAllText(dp, new UTF8Encoding(false)))!.AsObject();
            check(Str(dpObj["schema"]) == "nf-sdir/1", "g04.reflow persisted document is nf-sdir/1");

            var shown = svc.Show(id);
            check(shown.Ok && Str(shown.Result?["id"]) == id && Str(shown.Result?["state"]) == "draft", "g04.reflow Show returns the saved draft");
            var missingShow = svc.Show("rfl_0000000000000000");
            check(!missingShow.Ok && missingShow.Error?.Code == "NF-RFL-011", "g04.reflow Show missing draft fails closed");
            check(!svc.Show("bogus").Ok, "g04.reflow Show invalid id rejected");

            var again = svc.Start(OrderId);
            check(again.Ok && Str(again.Result?["id"]) == id && (again.Result?["decisions"] as JsonArray)?.Count == 0,
                "g04.reflow Start same source reopens the same draft");
            var latest = svc.Start(OrderId, "latest");
            check(latest.Ok && Str(latest.Result?["id"]) == id, "g04.reflow Start run=latest");
            var byId = svc.Start(OrderId, RunId);
            check(byId.Ok && Str(byId.Result?["id"]) == id, "g04.reflow Start by run_id");
            var byDir = svc.Start(OrderId, "runs/po_reflow-0001/r1-01");
            check(byDir.Ok && Str(byDir.Result?["id"]) == id, "g04.reflow Start by run_dir");
            var byBase = svc.Start(OrderId, "r1-01");
            check(byBase.Ok && Str(byBase.Result?["id"]) == id, "g04.reflow Start by run_dir basename");
            var badRun = svc.Start(OrderId, "no-such-run");
            check(!badRun.Ok && badRun.Error?.Code == "NF-RFL-001" && (badRun.Error?.Message.Contains("no-such-run") ?? false),
                "g04.reflow Start unknown run rejected");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static void StartSourceErrors(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("reflow-src-errors");
        try
        {
            var svc = new ReflowService(client, home);
            var op = PathOf(home, "orders", OrderId + ".json");
            foreach (var rd in new[] { "../escape", "/abs", "a\\b", "a:b", "a//b", "a/./b" })
            {
                Seed(home);
                var o = Order();
                o["runs"]![0]!["run_dir"] = rd;
                CoreTestSupport.WriteText(op, o.ToJsonString());
                var r = svc.Start(OrderId);
                check(!r.Ok && r.Error?.Code == "NF-RFL-003" && (r.Error?.Message.Contains("run_dir") ?? false),
                    "g04.reflow Start unsafe run_dir: " + rd);
            }

            Seed(home);
            File.Delete(RunFile(home, "run.json"));
            check(svc.Start(OrderId).Error?.Code == "NF-RFL-001", "g04.reflow Start without run.json fails closed");
            CoreTestSupport.WriteText(RunFile(home, "run.json"), "{bad");
            check(svc.Start(OrderId).Error?.Code == "NF-RFL-001", "g04.reflow Start corrupt run.json fails closed");

            Seed(home);
            var pp = RunFile(home, "provenance.json");
            File.Delete(pp);
            check(svc.Start(OrderId).Error?.Code == "NF-RFL-002", "g04.reflow Start without provenance.json fails closed");
            CoreTestSupport.WriteText(pp, "{bad");
            check(svc.Start(OrderId).Error?.Code == "NF-RFL-002", "g04.reflow Start corrupt provenance.json fails closed");

            foreach (var bad in new[] { "", "/abs.md", "../escape.md", "a\\b.md" })
            {
                Seed(home);
                var p = Prov();
                p["artifact"] = bad;
                CoreTestSupport.WriteText(pp, p.ToJsonString());
                var r = svc.Start(OrderId);
                check(!r.Ok && r.Error?.Code == "NF-RFL-003", "g04.reflow Start unsafe provenance.artifact: [" + bad + "]");
            }
            Seed(home);
            var provMissing = Prov();
            provMissing["artifact"] = "missing.md";
            CoreTestSupport.WriteText(pp, provMissing.ToJsonString());
            var miss = svc.Start(OrderId);
            check(!miss.Ok && miss.Error?.Code == "NF-RFL-002" && (miss.Error?.Message.Contains("missing.md") ?? false),
                "g04.reflow Start artifact not in run dir rejected");

            Seed(home);
            File.WriteAllBytes(RunFile(home, "result.md"), new byte[] { 0xC3, 0x28, 0xFF, 0x41 });
            var notUtf8 = svc.Start(OrderId);
            check(!notUtf8.Ok && notUtf8.Error?.Code == "NF-RFL-002" && (notUtf8.Error?.Message.Contains("UTF-8") ?? false),
                "g04.reflow Start non-UTF8 artifact rejected");
            Seed(home);
            File.WriteAllBytes(RunFile(home, "result.md"), Array.Empty<byte>());
            var empty = svc.Start(OrderId);
            check(!empty.Ok && empty.Error?.Code == "NF-RFL-002" && (empty.Error?.Message.Contains("为空") ?? false),
                "g04.reflow Start empty artifact rejected");

            // 非文本交付物：provenance 指向的 artifact 是 run 里的目录 → 读失败被归为 NF-RFL-002
            Seed(home);
            CoreTestSupport.WriteText(RunFile(home, "provenance.json"), ProvWithArtifact("adir"));
            Directory.CreateDirectory(RunFile(home, "adir"));
            var dirArt = svc.Start(OrderId);
            check(!dirArt.Ok && dirArt.Error?.Code == "NF-RFL-002", "g04.reflow Start artifact that is a directory rejected");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static string ProvWithArtifact(string artifact)
    {
        var p = Prov();
        p["artifact"] = artifact;
        return p.ToJsonString();
    }

    private static void StartSdirVariants(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("reflow-sdir-ok");
        try
        {
            Seed(home);
            var svc = new ReflowService(client, home);
            var imp = client.Call(CoreOps.op_sdir_import, new JsonObject
            {
                ["markdown"] = ReflowFixtureData.ResultMd,
                ["created_at"] = "2026-12-16T16:00:00+08:00",
                ["source"] = new JsonObject { ["name"] = "result.md", ["mime"] = "text/markdown" },
            });
            check(imp.Ok && imp.Result is JsonObject, "g04.reflow sdir-import via real core");
            var sdir = imp.Result!.AsObject().DeepClone().AsObject();
            sdir["meta"]!["created_at"] = "2026-01-01T00:00:00+08:00";
            var sdirFile = PathOf(home, "sdir-ok.json");
            CoreTestSupport.WriteText(sdirFile, sdir.ToJsonString());
            var expectedDocId = "doc-" + CoreTestSupport.CanonicalDigest(client, sdir)[..12];
            var via = svc.Start(OrderId, null, sdirFile);
            check(via.Ok, "g04.reflow Start with valid --sdir [" + via.Error?.Code + " " + via.Error?.Message + "]");
            check(Str(via.Result?["source"]?["artifact_kind"]) == "nf-sdir", "g04.reflow explicit sdir source artifact_kind nf-sdir");
            check(Str(via.Result?["source"]?["document_id"]) == expectedDocId, "g04.reflow explicit sdir document_id comes from supplied document");
            check((via.Result?["source"]?["blocks"] as JsonArray)?.Count == 7, "g04.reflow explicit sdir yields seven anchored blocks");

            // tampered sources[0].bytes_sha → 核心拒绝（made !Ok）
            var bad = sdir.DeepClone().AsObject();
            bad["sources"]![0]!["bytes_sha"] = new string('0', 64);
            CoreTestSupport.WriteText(sdirFile, bad.ToJsonString());
            var rbad = svc.Start(OrderId, null, sdirFile);
            check(!rbad.Ok && rbad.Error is not null, "g04.reflow explicit sdir with wrong bytes_sha rejected by core");

            // float 不可 canonical → DigestOf 返回 ""、docId 退化为 doc-，写入失败被返回
            var hf = CoreTestSupport.NewHome("reflow-sdir-float");
            try
            {
                Seed(hf);
                var fdoc = sdir.DeepClone().AsObject();
                fdoc["extra_float"] = 1.5;
                var ff = PathOf(hf, "sdir-float.json");
                CoreTestSupport.WriteText(ff, fdoc.ToJsonString());
                var svcf = new ReflowService(client, hf);
                var rfloat = svcf.Start(OrderId, null, ff);
                check(!rfloat.Ok && rfloat.Error is not null,
                    "g04.reflow sdir with float cannot canonicalize → fail closed [" + rfloat.Error?.Code + "]");
                check(rfloat.Error?.Code == "NF-E-006", "g04.reflow sdir canonical failure surfaces core NF-E-006");
            }
            finally { CoreTestSupport.TryDelete(hf); }
        }
        finally { CoreTestSupport.TryDelete(home); }

        // 自动 sdir-import 失败（缺 created_at）→ 原样返回 sdirRes
        var hfail = CoreTestSupport.NewHome("reflow-sdir-fail");
        try
        {
            Seed(hfail);
            var o = Order();
            o["updated_at"] = "";
            o["created_at"] = "";
            CoreTestSupport.WriteText(PathOf(hfail, "orders", OrderId + ".json"), o.ToJsonString());
            var r = new ReflowService(client, hfail).Start(OrderId);
            check(!r.Ok && r.Error is not null && r.Result is null, "g04.reflow auto sdir-import failure is returned [" + r.Error?.Code + "]");
        }
        finally { CoreTestSupport.TryDelete(hfail); }

        // 自动 sdir 成功但块无法锚定/为空 → reflow-start 核心拒绝（made !Ok）
        var hws = CoreTestSupport.NewHome("reflow-sdir-whitespace");
        try
        {
            Seed(hws);
            CoreTestSupport.WriteText(RunFile(hws, "result.md"), "   \n");
            var r = new ReflowService(client, hws).Start(OrderId);
            check(!r.Ok && r.Error is not null, "g04.reflow whitespace-only artifact has no anchorable blocks [" + r.Error?.Code + "]");
        }
        finally { CoreTestSupport.TryDelete(hws); }
    }

    private static void StartPackRefBranches(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("reflow-pack");
        try
        {
            Seed(home);
            var svc = new ReflowService(client, home);
            var op = PathOf(home, "orders", OrderId + ".json");

            var noRecipe = Order();
            noRecipe["recipe"] = null;
            noRecipe["release_digest"] = FrozenDigest(client, noRecipe);
            CoreTestSupport.WriteText(op, noRecipe.ToJsonString());
            var r1 = svc.Start(OrderId);
            check(r1.Ok && r1.Result?["source"]?["pack_ref"] is null,
                "g04.reflow Start with recipe=null omits pack_ref [" + r1.Error?.Code + " " + r1.Error?.Message + "]");

            var badRecipe = Order();
            badRecipe["recipe"] = "nope";
            CoreTestSupport.WriteText(op, badRecipe.ToJsonString());
            check(!svc.Start(OrderId).Ok, "g04.reflow Start non-object recipe rejected by core");

            var emptyId = Order();
            emptyId["recipe"]!["id"] = "";
            CoreTestSupport.WriteText(op, emptyId.ToJsonString());
            check(!svc.Start(OrderId).Ok, "g04.reflow Start empty recipe.id rejected");

            var emptyDig = Order();
            emptyDig["recipe"]!["digest"] = "";
            CoreTestSupport.WriteText(op, emptyDig.ToJsonString());
            check(!svc.Start(OrderId).Ok, "g04.reflow Start empty recipe.digest rejected");

            Seed(home);
            Directory.Delete(PathOf(home, "recipes"), true);
            var r2 = svc.Start(OrderId);
            check(r2.Ok && r2.Result?["source"]?["pack_ref"] is null,
                "g04.reflow Start without recipes dir succeeds with no pack_ref [" + r2.Error?.Code + " " + r2.Error?.Message + "]");
        }
        finally { CoreTestSupport.TryDelete(home); }

        // recipes 目录扫描：坏 JSON / 不同 id / 同 id 异 digest / 同 id+digest 但 refs.pack 非对象
        var scan = CoreTestSupport.NewHome("reflow-pack-scan");
        try
        {
            Seed(scan);
            var svc = new ReflowService(client, scan);
            var rdir = PathOf(scan, "recipes");
            File.Delete(PathOf(rdir, "rcp-reflow-demo.json"));
            CoreTestSupport.WriteText(PathOf(rdir, "a-bad.json"), "{bad");
            CoreTestSupport.WriteText(PathOf(rdir, "b-other.json"), "{\"id\":\"rcp-other\"}");
            CoreTestSupport.WriteText(PathOf(rdir, "c-wrong.json"), "{\"id\":\"rcp-reflow-demo\",\"junk\":1}");
            var candidate = new JsonObject
            {
                ["id"] = "rcp-reflow-demo",
                ["refs"] = new JsonObject { ["pack"] = "not-an-object" },
            };
            CoreTestSupport.WriteJson(PathOf(rdir, "d-nopack.json"), candidate);
            var o = Order();
            o["recipe"]!["digest"] = CoreTestSupport.CanonicalDigest(client, candidate);
            o["release_digest"] = FrozenDigest(client, o);
            CoreTestSupport.WriteText(PathOf(scan, "orders", OrderId + ".json"), o.ToJsonString());
            var r = svc.Start(OrderId);
            check(r.Ok && r.Result?["source"]?["pack_ref"] is null,
                "g04.reflow Start skips bad/mismatched recipes and refs.pack non-object [" + r.Error?.Code + " " + r.Error?.Message + "]");

            // 同 id+digest 但完全没有 refs → 也不得选到 pack
            File.Delete(PathOf(rdir, "d-nopack.json"));
            var noRefs = new JsonObject { ["id"] = "rcp-reflow-demo" };
            CoreTestSupport.WriteJson(PathOf(rdir, "d-norefs.json"), noRefs);
            o["recipe"]!["digest"] = CoreTestSupport.CanonicalDigest(client, noRefs);
            o["release_digest"] = FrozenDigest(client, o);
            CoreTestSupport.WriteText(PathOf(scan, "orders", OrderId + ".json"), o.ToJsonString());
            var r2 = svc.Start(OrderId);
            check(r2.Ok && r2.Result?["source"]?["pack_ref"] is null,
                "g04.reflow Start accepts recipe without refs.pack as no pack_ref [" + r2.Error?.Code + " " + r2.Error?.Message + "]");
        }
        finally { CoreTestSupport.TryDelete(scan); }
    }

    private static void DocumentConflictBranches(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("reflow-docs");
        try
        {
            Seed(home);
            var svc = new ReflowService(client, home);
            var made = svc.Start(OrderId);
            check(made.Ok, "g04.reflow docs start [" + made.Error?.Code + " " + made.Error?.Message + "]");
            var draft = made.Result!.AsObject();
            var id = Str(draft["id"]);
            var docId = Str(draft["source"]?["document_id"]);
            var dp = PathOf(home, "documents", docId + ".json");
            check(File.Exists(dp), "g04.reflow doc file present");

            // 同 id 不同内容 → NF-RFL-003，不覆盖冲突文档
            CoreTestSupport.WriteJson(dp, new JsonObject { ["schema"] = "nf-sdir/1", ["blocks"] = new JsonArray() });
            var conflict = svc.Start(OrderId);
            check(!conflict.Ok && conflict.Error?.Code == "NF-RFL-003"
                && (conflict.Error?.Message.Contains("内容不同") ?? false), "g04.reflow SaveDocument conflicts with existing same-id document");

            // 坏 JSON 的既有文档：ReadObj null → 视作无内容冲突 → 继续重开草案
            CoreTestSupport.WriteText(dp, "{bad");
            var reopen = svc.Start(OrderId);
            check(reopen.Ok && Str(reopen.Result?["id"]) == id, "g04.reflow corrupt existing document does not block reopening");
            check(File.ReadAllText(dp, new UTF8Encoding(false)) == "{bad", "g04.reflow corrupt document file not overwritten on reopen");

            // 数组 JSON 同样被当作非对象
            CoreTestSupport.WriteText(dp, "[]");
            var arrReopen = svc.Start(OrderId);
            check(arrReopen.Ok && Str(arrReopen.Result?["id"]) == id, "g04.reflow array existing document treated as corrupt");

            // 删除后重开：SaveDocument 重新原子落盘同一文档
            File.Delete(dp);
            var rewrite = svc.Start(OrderId);
            check(rewrite.Ok && File.Exists(dp), "g04.reflow missing document is rewritten on reopen");
            check(Str(JsonNode.Parse(File.ReadAllText(dp, new UTF8Encoding(false)))?["schema"]) == "nf-sdir/1", "g04.reflow rewritten document is nf-sdir/1");

            // 同 content 不同排版（canonical digest 相同）→ 不判冲突也不重写
            var pretty = JsonNode.Parse(File.ReadAllText(dp, new UTF8Encoding(false)))!.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true });
            CoreTestSupport.WriteText(dp, pretty);
            var same = svc.Start(OrderId);
            check(same.Ok && Str(same.Result?["id"]) == id, "g04.reflow same canonical content in differently formatted document accepted");
            check(File.ReadAllText(dp, new UTF8Encoding(false)) == pretty, "g04.reflow same-content document left untouched");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static void SelectDecideRemove(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("reflow-select");
        try
        {
            Seed(home);
            var svc = new ReflowService(client, home);
            var made = svc.Start(OrderId);
            check(made.Ok, "g04.reflow select start [" + made.Error?.Code + " " + made.Error?.Message + "]");
            var draft = made.Result!.AsObject();
            var id = Str(draft["id"]);
            var mage = BlockId(draft, "法师");
            var tower = BlockId(draft, "塔");
            var body = BlockId(draft, "正文内容。");

            var sel = svc.Select(id, new JsonObject { ["kind"] = "block", ["block_id"] = mage });
            check(sel.Ok && Str(sel.Result?["schema"]) == "nf-reflow-selection/1", "g04.reflow Select block ok [" + sel.Error?.Code + " " + sel.Error?.Message + "]");
            check(Str(sel.Result?["text"]) == "法师" && Str(sel.Result?["text_digest"]) == Sha("法师"), "g04.reflow Select block returns exact text + digest");
            check(Str(sel.Result?["offset_encoding"]) == "utf-16", "g04.reflow Select declares utf-16 offsets");
            var rangeSel = svc.Select(id, new JsonObject { ["kind"] = "range", ["block_id"] = BlockId(draft, "品牌口号：以证据说话。"), ["start"] = 0, ["end"] = 2 });
            check(rangeSel.Ok && Str(rangeSel.Result?["text"]) == "品牌", "g04.reflow Select utf-16 range returns exact slice");
            var badSel = svc.Select(id, new JsonObject { ["kind"] = "block", ["block_id"] = "b9999" });
            check(!badSel.Ok && badSel.Error?.Code == "NF-RFL-004", "g04.reflow Select unknown block rejected");
            var emptyRange = svc.Select(id, new JsonObject { ["kind"] = "range", ["block_id"] = mage, ["start"] = 2, ["end"] = 2 });
            check(!emptyRange.Ok && emptyRange.Error?.Code == "NF-RFL-004", "g04.reflow Select empty range rejected");
            var noDraftSel = svc.Select("rfl_0000000000000000", new JsonObject { ["kind"] = "block", ["block_id"] = mage });
            check(!noDraftSel.Ok && noDraftSel.Error?.Code == "NF-RFL-011", "g04.reflow Select missing draft fails closed");

            var badRole = svc.Decide(id, new JsonObject { ["role"] = "bogus", ["block_id"] = mage });
            check(!badRole.Ok && badRole.Error?.Code == "NF-RFL-005", "g04.reflow Decide invalid role rejected by core");
            var noDraftDecide = svc.Decide("rfl_0000000000000000", FixedDecision(mage));
            check(!noDraftDecide.Ok && noDraftDecide.Error?.Code == "NF-RFL-011", "g04.reflow Decide missing draft fails closed");
            var noDraftRemove = svc.DecideRemoveBlock("rfl_0000000000000000", mage);
            check(!noDraftRemove.Ok && noDraftRemove.Error?.Code == "NF-RFL-011", "g04.reflow DecideRemoveBlock missing draft fails closed");

            var fixed1 = svc.Decide(id, FixedDecision(mage));
            check(fixed1.Ok && (fixed1.Result?["decisions"] as JsonArray)?.Count == 1, "g04.reflow Decide fixed ok [" + fixed1.Error?.Code + " " + fixed1.Error?.Message + "]");
            check(Str(fixed1.Result?["decisions"]?[0]?["fixed"]?["sha256"]) == Sha("法师"), "g04.reflow Decide fixed sha256 equals source text digest");
            var reopened = svc.Start(OrderId);
            check(reopened.Ok && Str(reopened.Result?["id"]) == id && (reopened.Result?["decisions"] as JsonArray)?.Count == 1,
                "g04.reflow Start reopens existing draft without overwriting decisions");

            // append 同一块整块范围：替换旧决定而不是堆叠
            var ap1 = svc.Decide(id, SlotDecision(mage, "角色"), append: true);
            check(ap1.Ok && (ap1.Result?["decisions"] as JsonArray)?.Count == 1, "g04.reflow Decide append same full-block selector replaces old decision");
            check(Str(ap1.Result?["decisions"]?[0]?["role"]) == "slot" && Str(ap1.Result?["decisions"]?[0]?["slot"]?["slot_id"]) == "SLT-01",
                "g04.reflow Decide slot gets SLT-01 and role slot");
            var ap2 = svc.Decide(id, FixedDecision(BlockId(draft, "开场")), append: true);
            check(ap2.Ok && (ap2.Result?["decisions"] as JsonArray)?.Count == 2, "g04.reflow Decide append on a block without decisions adds one");

            // append 同块不同 range：保留旧分段并追加
            var r1 = svc.Decide(id, RangeDecision(body, 0, 2));
            check(r1.Ok && (r1.Result?["decisions"] as JsonArray)?.Count == 3, "g04.reflow Decide range fixed decision accepted");
            var r2 = svc.Decide(id, RangeDecision(body, 2, 5), append: true);
            check(r2.Ok && (r2.Result?["decisions"] as JsonArray)?.Count == 4, "g04.reflow Decide append different range keeps previous range");
            var r2b = svc.Decide(id, RangeDecision(body, 2, 5), append: true);
            check(r2b.Ok && (r2b.Result?["decisions"] as JsonArray)?.Count == 4, "g04.reflow Decide append identical range does not duplicate");
            var rfull = svc.Decide(id, FixedDecision(body));
            check(rfull.Ok && (rfull.Result?["decisions"] as JsonArray)?.Count == 3, "g04.reflow Decide replace whole block collapses range partitions");

            var tf = svc.Decide(id, FixedDecision(tower));
            check(tf.Ok && (tf.Result?["decisions"] as JsonArray)?.Count == 4, "g04.reflow Decide another fixed adds decision");
            var removed = svc.DecideRemoveBlock(id, tower);
            check(removed.Ok && (removed.Result?["decisions"] as JsonArray)?.Count == 3, "g04.reflow DecideRemoveBlock removes that block decisions");
            var removedArr = removed.Result?["decisions"] as JsonArray;
            check(removedArr is not null && removedArr.All(d => Str(d?["selector"]?["block_id"]) != tower), "g04.reflow DecideRemoveBlock only drops target block");
            var emptyRemove = svc.DecideRemoveBlock(id, "");
            check(!emptyRemove.Ok && emptyRemove.Error is not null, "g04.reflow DecideRemoveBlock empty block id rejected by core");
            var noMatchRemove = svc.DecideRemoveBlock(id, "b9999");
            check(noMatchRemove.Ok && (noMatchRemove.Result?["decisions"] as JsonArray)?.Count == 3, "g04.reflow DecideRemoveBlock unknown block leaves decisions");

            var disk = svc.Show(id);
            check(disk.Ok && (disk.Result?["decisions"] as JsonArray)?.Count == 3, "g04.reflow decisions persisted to draft file");
            var rpText = File.ReadAllText(PathOf(home, "reflows", id + ".json"), new UTF8Encoding(false));
            check(!rpText.Contains('\n') && (JsonNode.Parse(rpText)?["decisions"] as JsonArray)?.Count == 3,
                "g04.reflow decided draft saved as canonical single-line JSON");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static void VerifiedCheckApplyLibrary(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("reflow-verified");
        try
        {
            Seed(home);
            var svc = new ReflowService(client, home);
            var made = svc.Start(OrderId);
            check(made.Ok, "g04.reflow verified start [" + made.Error?.Code + " " + made.Error?.Message + "]");
            var draft = made.Result!.AsObject();
            var id = Str(draft["id"]);
            var bx = new Dictionary<string, string>
            {
                ["开场"] = BlockId(draft, "开场"),
                ["法师"] = BlockId(draft, "法师"),
                ["塔"] = BlockId(draft, "塔"),
                ["正文"] = BlockId(draft, "正文"),
                ["正文内容。"] = BlockId(draft, "正文内容。"),
                ["正文不得为空。"] = BlockId(draft, "正文不得为空。"),
                ["品牌口号：以证据说话。"] = BlockId(draft, "品牌口号：以证据说话。"),
            };

            // 未决草案：check 报 blocked（core 仍返回 ok 响应，report.ok=false）
            var pre = svc.Check(id);
            var preReport = pre.Result?["report"] as JsonObject;
            check(pre.Ok && preReport is not null, "g04.reflow Check on draft returns report [" + pre.Error?.Code + " " + pre.Error?.Message + "]");
            check(BoolOf(preReport?["ok"]) == false && Str(preReport?["verdict"]) == "blocked", "g04.reflow Check draft is blocked");
            check(IntOf(preReport?["coverage"]?["covered"]) == 0 && IntOf(preReport?["coverage"]?["total_blocks"]) == 7
                && (preReport?["coverage"]?["missing"] as JsonArray)?.Count == 7, "g04.reflow Check blocked reports 7 missing blocks");
            check(preReport?["issues"] is JsonArray { Count: > 0 }, "g04.reflow Check blocked carries issues");

            var missingCheck = svc.Check("rfl_0000000000000000");
            check(!missingCheck.Ok && missingCheck.Error?.Code == "NF-RFL-011", "g04.reflow Check missing draft fails closed");
            var missingApply = svc.Apply("rfl_0000000000000000", null, confirm: true);
            check(!missingApply.Ok && missingApply.Error?.Code == "NF-RFL-011", "g04.reflow Apply missing draft fails closed");

            var preLib = svc.Check(id, fromLibrary: true);
            check(!preLib.Ok && preLib.Error?.Code == "NF-RFL-011" && (preLib.Error?.Message.Contains("template.md") ?? false),
                "g04.reflow Check from-library before apply reports missing saved template");

            void D(JsonObject decision, string label)
            {
                var r = svc.Decide(id, decision);
                check(r.Ok, "g04.reflow verified decide " + label + " [" + r.Error?.Code + " " + r.Error?.Message + "]");
            }
            D(FixedDecision(bx["开场"]), "开场 fixed");
            D(SlotDecision(bx["法师"], "角色"), "法师 slot");
            D(SlotDecision(bx["塔"], "地点"), "塔 slot");
            var partial = svc.Check(id);
            var partialReport = partial.Result?["report"] as JsonObject;
            check(partial.Ok && IntOf(partialReport?["coverage"]?["covered"]) == 3
                && (partialReport?["coverage"]?["missing"] as JsonArray)?.Count == 4,
                "g04.reflow Check partial coverage counts 3 covered / 4 missing");
            check(BoolOf(partialReport?["ok"]) == false && Str(partialReport?["verdict"]) == "blocked", "g04.reflow Check partial stays blocked");

            D(FixedDecision(bx["正文"]), "正文 fixed");
            D(SlotDecision(bx["正文内容。"], "正文"), "正文内容 slot");
            D(RuleDecision(bx["正文不得为空。"]), "正文不得为空 rule");
            D(AssetDecision(bx["品牌口号：以证据说话。"]), "口号 asset");

            var verified = svc.Check(id);
            var rep = verified.Result?["report"] as JsonObject;
            check(verified.Ok && rep is not null, "g04.reflow Check verified ok [" + verified.Error?.Code + " " + verified.Error?.Message + "]");
            check(BoolOf(rep?["ok"]) && Str(rep?["verdict"]) == "verified" && Str(rep?["state"]) == "verified", "g04.reflow Check all 7 decisions → verified");
            check(IntOf(rep?["coverage"]?["covered"]) == 7 && (rep?["coverage"]?["missing"] as JsonArray)?.Count == 0,
                "g04.reflow Check verified coverage covers all 7 blocks");
            check(BoolOf(rep?["replay"]?["matched"]) == true
                && Str(rep?["replay"]?["expected_digest"]) == ArtifactDigest
                && Str(rep?["replay"]?["actual_digest"]) == ArtifactDigest, "g04.reflow Check replay exact_bytes matches artifact digest");
            check(Str(rep?["replay"]?["inputs"]?["SLT-01"]) == "法师" && Str(rep?["replay"]?["inputs"]?["SLT-02"]) == "塔"
                && Str(rep?["replay"]?["inputs"]?["SLT-03"]) == "正文内容。", "g04.reflow Check replay inputs are slot examples");
            check(IntOf(rep?["derived"]?["slot_count"]) == 3 && IntOf(rep?["derived"]?["fixed_count"]) == 2
                && IntOf(rep?["derived"]?["asset_count"]) == 1 && IntOf(rep?["derived"]?["rule_count"]) == 1
                && IntOf(rep?["derived"]?["omit_count"]) == 0, "g04.reflow Check derived counts 3 slot / 2 fixed / 1 asset / 1 rule");
            var verifiedDigest = Str(rep?["reflow_digest"]);
            check(verifiedDigest.Length == 64, "g04.reflow Check report carries reflow_digest");
            check(Str(verified.Result?["reflow"]?["state"]) == "verified", "g04.reflow Check returns updated verified reflow");
            check(Str(svc.Show(id).Result?["state"]) == "verified", "g04.reflow verified state persisted by Check");
            check((svc.Show(id).Result?["decisions"] as JsonArray)?.Count == 7, "g04.reflow Check persisted verified decisions");

            // Apply 的失败边界：未确认 / digest 过期
            var unconfirmed = svc.Apply(id, null, confirm: false);
            check(!unconfirmed.Ok && unconfirmed.Error?.Code == "NF-RFL-009"
                && (unconfirmed.Error?.Message.Contains("confirm") ?? false), "g04.reflow Apply without confirm rejected");
            check(!Directory.Exists(PathOf(home, "templates")) && !Directory.Exists(PathOf(home, "assets")),
                "g04.reflow Apply rejected does not write library");
            var staleApply = svc.Apply(id, new string('0', 64));
            check(!staleApply.Ok && staleApply.Error?.Code == "NF-RFL-009"
                && (staleApply.Error?.Message.Contains("expect_digest") ?? false), "g04.reflow Apply with wrong expect_digest rejected");

            var applied = svc.Apply(id, verifiedDigest, confirm: true);
            check(applied.Ok, "g04.reflow Apply verified draft ok [" + applied.Error?.Code + " " + applied.Error?.Message + "]");
            var ar = applied.Result as JsonObject;
            check(BoolOf(ar?["applied"]) && BoolOf(ar?["already_applied"]) == false, "g04.reflow Apply reports applied new library objects");
            check(Str(ar?["reflow_id"]) == id && Str(ar?["reflow_digest"]) == verifiedDigest, "g04.reflow Apply echoes reflow id/digest");
            var rid = Str(ar?["recipe"]?["id"]);
            var tid = Str(ar?["template"]?["id"]);
            check(rid.StartsWith("rcp-rfl-", StringComparison.Ordinal) && rid != "rcp-reflow-demo", "g04.reflow Apply creates new rcp-rfl-* recipe");
            check(File.Exists(PathOf(home, "recipes", rid + ".json")), "g04.reflow Apply writes recipes/<id>.json");
            check(File.Exists(PathOf(home, "templates", tid + ".json")), "g04.reflow Apply writes templates/<id>.json");
            var tmd = PathOf(home, "templates", tid, "template.md");
            check(File.Exists(tmd), "g04.reflow Apply writes templates/<id>/template.md");
            if (File.Exists(tmd))
            {
                var t = File.ReadAllText(tmd, new UTF8Encoding(false));
                check(t.Contains("{{SLT-01}}") && t.Contains("{{SLT-02}}") && t.Contains("{{SLT-03}}")
                    && t.Contains("正文不得为空。") && t.Contains("品牌口号：以证据说话。"), "g04.reflow Apply template keeps fixed text and slot placeholders");
            }
            var sloganDigest = Sha("品牌口号：以证据说话。");
            var expectedAsset = "a_rfl-" + Sha("nf-asset:" + sloganDigest)[..12];
            var assets = ar?["assets"] as JsonArray;
            check(assets?.Any(a => Str(a?["id"]) == expectedAsset) == true, "g04.reflow Apply asset id derives from content digest");
            check(File.Exists(PathOf(home, "assets", "content", sloganDigest)), "g04.reflow Apply writes content-addressed asset content");
            check(Str(svc.Show(id).Result?["state"]) == "applied", "g04.reflow Show state applied after Apply");

            // 二次 apply：相同草案幂等，already_applied=true
            var again = svc.Apply(id, null, confirm: true);
            check(again.Ok && BoolOf(again.Result?["already_applied"]) == true && Str(again.Result?["recipe"]?["id"]) == rid,
                "g04.reflow second Apply is idempotent (already_applied=true) [" + again.Error?.Code + " " + again.Error?.Message + "]");

            // 库模板重放成功；改模板固定原文 → replay differs；恢复后再次 verified
            var libOk = svc.Check(id, fromLibrary: true);
            check(libOk.Ok && BoolOf(libOk.Result?["report"]?["ok"]) && BoolOf(libOk.Result?["report"]?["replay"]?["matched"]),
                "g04.reflow Check from-library replays saved template");
            var originalTemplate = File.ReadAllText(tmd, new UTF8Encoding(false));
            CoreTestSupport.WriteText(tmd, originalTemplate.Replace("## 开场", "## 开场（被改）"));
            var libBad = svc.Check(id, fromLibrary: true);
            var libBadReport = libBad.Result?["report"] as JsonObject;
            check(libBad.Ok && BoolOf(libBadReport?["ok"]) == false && BoolOf(libBadReport?["replay"]?["matched"]) == false
                && HasIssue(libBadReport, "NF-RFL-007"), "g04.reflow Check from-library detects tampered template fixed text");
            CoreTestSupport.WriteText(tmd, originalTemplate);
            var libAgain = svc.Check(id, fromLibrary: true);
            check(libAgain.Ok && BoolOf(libAgain.Result?["report"]?["ok"]), "g04.reflow Check from-library restored template verifies again");

            // 源被改（order / provenance / document / artifact）→ stale，Apply 也失败
            var op = PathOf(home, "orders", OrderId + ".json");
            var tamperedOrder = Order();
            tamperedOrder["title"] = "被改标题";
            CoreTestSupport.WriteText(op, tamperedOrder.ToJsonString());
            var stale = svc.Check(id);
            var staleReport = stale.Result?["report"] as JsonObject;
            check(stale.Ok && BoolOf(staleReport?["ok"]) == false && Str(staleReport?["state"]) == "stale"
                && HasIssue(staleReport, "NF-RFL-008"), "g04.reflow Check detects tampered order as stale");
            check(Str(svc.Show(id).Result?["state"]) == "stale", "g04.reflow stale state persisted by Check");
            var staleApplyNow = svc.Apply(id, null, confirm: true);
            check(!staleApplyNow.Ok && staleApplyNow.Error?.Code == "NF-RFL-008", "g04.reflow Apply on stale draft rejected");
            Seed(home);
            var restoredOrder = svc.Check(id);
            check(restoredOrder.Ok && BoolOf(restoredOrder.Result?["report"]?["ok"]), "g04.reflow restored source verifies again");

            var pp = RunFile(home, "provenance.json");
            var tamperedProv = Prov();
            tamperedProv["artifact_digest"] = new string('0', 64);
            CoreTestSupport.WriteText(pp, tamperedProv.ToJsonString());
            var staleProv = svc.Check(id);
            check(staleProv.Ok && BoolOf(staleProv.Result?["report"]?["ok"]) == false
                && Str(staleProv.Result?["report"]?["state"]) == "stale", "g04.reflow Check detects tampered provenance digest as stale");
            Seed(home);

            var docPath = PathOf(home, "documents", Str(draft["source"]?["document_id"]) + ".json");
            var originalDoc = File.ReadAllText(docPath, new UTF8Encoding(false));
            var tamperedDoc = JsonNode.Parse(originalDoc)!.AsObject();
            tamperedDoc["blocks"]![0]!["children"]![0]!["text"] = "被改块";
            CoreTestSupport.WriteText(docPath, tamperedDoc.ToJsonString());
            var staleDoc = svc.Check(id);
            check(staleDoc.Ok && BoolOf(staleDoc.Result?["report"]?["ok"]) == false
                && Str(staleDoc.Result?["report"]?["state"]) == "stale", "g04.reflow Check detects tampered block document as stale");
            CoreTestSupport.WriteText(docPath, originalDoc);

            var apath = RunFile(home, "result.md");
            var originalArtifact = ReflowFixtureData.ResultMd;
            CoreTestSupport.WriteText(apath, originalArtifact + "x");
            var staleArt = svc.Check(id);
            check(staleArt.Ok && BoolOf(staleArt.Result?["report"]?["ok"]) == false, "g04.reflow Check detects changed artifact bytes");
            CoreTestSupport.WriteText(apath, originalArtifact);
            var restored = svc.Check(id);
            check(restored.Ok && BoolOf(restored.Result?["report"]?["ok"]), "g04.reflow Check restored artifact verifies again");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static void ContextBranches(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("reflow-context");
        try
        {
            Seed(home);
            var svc = new ReflowService(client, home);
            var made = svc.Start(OrderId);
            check(made.Ok, "g04.reflow context start [" + made.Error?.Code + " " + made.Error?.Message + "]");
            var draft = made.Result!.AsObject();
            var id = Str(draft["id"]);
            var rp = PathOf(home, "reflows", id + ".json");
            var originalDraft = File.ReadAllText(rp, new UTF8Encoding(false));
            var docId = Str(draft["source"]?["document_id"]);
            var docPath = PathOf(home, "documents", docId + ".json");
            var originalDoc = File.ReadAllText(docPath, new UTF8Encoding(false));

            void RestoreDraft() => CoreTestSupport.WriteText(rp, originalDraft);
            bool ReportBlocked(CoreResponse r)
            {
                if (!r.Ok) return false;
                var rep = r.Result?["report"] as JsonObject;
                return rep is not null && BoolOf(rep["ok"]) == false;
            }

            // order 缺失/损坏 → ContextOf 得到空 order → core 拒绝（env !Ok）
            File.Delete(PathOf(home, "orders", OrderId + ".json"));
            check(ReportBlocked(svc.Check(id)), "g04.reflow Check with missing order reports blocked/stale");
            CoreTestSupport.WriteText(PathOf(home, "orders", OrderId + ".json"), "{bad");
            check(ReportBlocked(svc.Check(id)), "g04.reflow Check with corrupt order reports blocked/stale");
            Seed(home);

            // run.json 缺失 → 空对象 → stale 报告；provenance 缺失 → artifact 文本为空 → core req_text 拒绝
            File.Delete(RunFile(home, "run.json"));
            check(ReportBlocked(svc.Check(id)), "g04.reflow Check with missing run.json reports blocked/stale");
            Seed(home);
            File.Delete(RunFile(home, "provenance.json"));
            check(!svc.Check(id).Ok, "g04.reflow Check with missing provenance.json fails closed (no artifact text)");
            Seed(home);

            // document 缺失/损坏 → 空文档 → stale 报告
            File.Delete(docPath);
            check(ReportBlocked(svc.Check(id)), "g04.reflow Check with missing document reports blocked/stale");
            CoreTestSupport.WriteText(docPath, "{bad");
            check(ReportBlocked(svc.Check(id)), "g04.reflow Check with corrupt document reports blocked/stale");
            CoreTestSupport.WriteText(docPath, originalDoc);

            // artifact 缺失 / 非 UTF-8 → ContextOf text="" → core req_text 拒绝（env !Ok）
            var apath = RunFile(home, "result.md");
            File.Delete(apath);
            check(!svc.Check(id).Ok, "g04.reflow Check with missing artifact fails closed");
            File.WriteAllBytes(apath, new byte[] { 0xC3, 0x28, 0xFF });
            check(!svc.Check(id).Ok, "g04.reflow Check with non-UTF8 artifact fails closed");
            Seed(home);

            // provenance artifact 不安全 / 为空 → SafeRel false 分支，文本不读
            var pp = RunFile(home, "provenance.json");
            foreach (var bad in new[] { "../escape.md", "" })
            {
                Seed(home);
                var p = Prov();
                p["artifact"] = bad;
                CoreTestSupport.WriteText(pp, p.ToJsonString());
                check(!svc.Check(id).Ok, "g04.reflow Check with unsafe provenance.artifact [" + bad + "] fails closed (no artifact text)");
            }
            Seed(home);

            // 改 draft 的 run_ref.run_dir：安全但不存在 / 不安全
            RestoreDraft();
            var dMissingRun = JsonNode.Parse(originalDraft)!.AsObject();
            dMissingRun["source"]!["run_ref"]!["run_dir"] = "runs/does-not-exist";
            CoreTestSupport.WriteText(rp, dMissingRun.ToJsonString());
            check(!svc.Check(id).Ok, "g04.reflow Check ContextOf missing run dir yields no artifact text → core rejects");
            RestoreDraft();
            var dUnsafeRun = JsonNode.Parse(originalDraft)!.AsObject();
            dUnsafeRun["source"]!["run_ref"]!["run_dir"] = "../escape";
            CoreTestSupport.WriteText(rp, dUnsafeRun.ToJsonString());
            check(!svc.Check(id).Ok, "g04.reflow Check ContextOf skips unsafe run_dir (no artifact text)");
            RestoreDraft();

            // 改 draft 的 order_ref.order_id → 指向不存在的订单文件
            var dMissingOrder = JsonNode.Parse(originalDraft)!.AsObject();
            dMissingOrder["source"]!["order_ref"]!["order_id"] = "po_missing-01";
            CoreTestSupport.WriteText(rp, dMissingOrder.ToJsonString());
            check(ReportBlocked(svc.Check(id)), "g04.reflow Check ContextOf missing order file yields empty order");
            RestoreDraft();

            // artifact_kind=iade-doc：blocks.json 存在/不存在 两条分支
            var blocksPath = PathOf(home, "documents", docId + ".blocks.json");
            var dIade = JsonNode.Parse(originalDraft)!.AsObject();
            dIade["source"]!["artifact_kind"] = "iade-doc";
            CoreTestSupport.WriteText(rp, dIade.ToJsonString());
            check(ReportBlocked(svc.Check(id)), "g04.reflow Check iade-doc draft without blocks.json reports blocked");
            CoreTestSupport.WriteText(blocksPath, "[]");
            check(ReportBlocked(svc.Check(id)), "g04.reflow Check iade-doc draft reads documents/<id>.blocks.json into ctx");
            CoreTestSupport.WriteText(blocksPath, "{bad");
            check(ReportBlocked(svc.Check(id)), "g04.reflow Check iade-doc corrupt blocks.json is ignored");
            File.Delete(blocksPath);
            RestoreDraft();

            // 最后恢复后再验证可回到 verified（同源重开仍可用）
            Seed(home);
            RestoreDraft();
            CoreTestSupport.WriteText(docPath, originalDoc);
            var final = svc.Check(id);
            var finalReport = final.Result?["report"] as JsonObject;
            check(final.Ok && finalReport is not null && Str(finalReport["verdict"]) == "blocked",
                "g04.reflow context restored source yields a normal blocked report again");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }
}
