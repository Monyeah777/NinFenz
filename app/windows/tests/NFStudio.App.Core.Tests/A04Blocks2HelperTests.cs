using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>A-04 blocks-2：BuildAddressStore / ReflowService.Start / RecipeCardService.StartDraft 拆出的 helper 单测
/// （RecipeCardService 的配方摘要 / 形态 / 槽 kind / 草稿输入 / 订单 id；ReflowService.PickRun 的 run 选择分支；不依赖 WinUI 或原生 core）。</summary>
internal static class A04Blocks2HelperTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            RecipeDraftHelperChecks(check);
            ReflowPickRunChecks(check);
        }
        catch (Exception ex)
        {
            check(false, "A04Blocks2HelperTests crashed: " + ex.Message);
        }
    }

    private static void RecipeDraftHelperChecks(Action<bool, string> check)
    {
        check(RecipeCardService.NormalizeDraftForm("") == "longform",
            "A04Blocks2 recipe: empty form falls back to longform");
        check(RecipeCardService.NormalizeDraftForm("cards") == "cards",
            "A04Blocks2 recipe: explicit form is kept");
        check(RecipeCardService.NormalizeDraftForm("   ") == "   ",
            "A04Blocks2 recipe: only empty form falls back (whitespace behavior kept verbatim)");

        foreach (var kind in new[] { "file", "text", "dataset", "url" })
            check(RecipeCardService.DraftSlotKind(kind) == kind, "A04Blocks2 recipe: known slot kind kept: " + kind);
        check(RecipeCardService.DraftSlotKind("weird") == "text", "A04Blocks2 recipe: unknown slot kind becomes text");
        check(RecipeCardService.DraftSlotKind("") == "text", "A04Blocks2 recipe: empty slot kind becomes text");

        var at = new DateTimeOffset(2026, 12, 26, 3, 4, 5, TimeSpan.Zero);
        check(RecipeCardService.OrderIdCandidate(at, new byte[] { 0x0a, 0x0b, 0x0c }) == "po_20261226-030405-0a0b0c",
            "A04Blocks2 recipe: draft order id keeps po_yyyyMMdd-HHmmss + 3-byte lowercase hex");
        check(RecipeCardService.OrderIdCandidate(at, new byte[] { 0xff, 0x00, 0x10 }) == "po_20261226-030405-ff0010",
            "A04Blocks2 recipe: draft order id hex is lowercase and zero padded");

        check(RecipeCardService.RecipeDigestText("abc", false) == "",
            "A04Blocks2 recipe: failed canonical yields empty recipe digest");
        var expected = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes("{\"a\":1}"))).ToLowerInvariant();
        check(RecipeCardService.RecipeDigestText("{\"a\":1}", true) == expected,
            "A04Blocks2 recipe: recipe digest is sha256 of the canonical text");
        check(RecipeCardService.RecipeDigestText("", true).Length == 64,
            "A04Blocks2 recipe: ok canonical with empty text still hashes the empty string");

        var slots = JsonNode.Parse("[{\"id\":\"s1\",\"kind\":\"file\"},{\"id\":\"\",\"kind\":\"file\"},{\"id\":\"s2\",\"kind\":\"weird\"},{\"kind\":\"text\"},42,{\"id\":\"s3\",\"kind\":\"dataset\"}]") as JsonArray;
        var inputs = RecipeCardService.BuildDraftInputs(slots);
        check(inputs.Count == 3, "A04Blocks2 recipe: draft inputs skip non-objects, empty ids and absent ids");
        check((string?)inputs[0]?["slot"] == "s1" && (string?)inputs[0]?["kind"] == "file"
              && inputs[0]?["uri"] is null && inputs[0]?["digest"] is null,
            "A04Blocks2 recipe: file slot keeps kind and null uri/digest placeholders");
        check((string?)inputs[1]?["slot"] == "s2" && (string?)inputs[1]?["kind"] == "text",
            "A04Blocks2 recipe: unknown slot kind is normalized to text");
        check((string?)inputs[2]?["slot"] == "s3" && (string?)inputs[2]?["kind"] == "dataset",
            "A04Blocks2 recipe: later slots keep their order and kind");
        check(RecipeCardService.BuildDraftInputs(null).Count == 0,
            "A04Blocks2 recipe: absent slots produce no inputs node");
        check(RecipeCardService.BuildDraftInputs(new JsonArray()).Count == 0,
            "A04Blocks2 recipe: empty slots produce no inputs node");
    }

    private static JsonObject RunRef(string id, string dir) => new() { ["run_id"] = id, ["run_dir"] = dir };

    private static JsonObject OrderWith(params JsonObject[] runs)
    {
        var arr = new JsonArray();
        foreach (var r in runs) arr.Add(r);
        return new JsonObject { ["runs"] = arr };
    }

    private static void ReflowPickRunChecks(Action<bool, string> check)
    {
        var svc = new ReflowService(null!, Path.Combine(Path.GetTempPath(), "nf-a04-blocks2-" + Guid.NewGuid().ToString("N")));
        var order = OrderWith(RunRef("r1", "runs/po-1/r1-01"), RunRef("r2", "runs/po-1/r2-01"));

        check(svc.PickRun(order, null, out var none) is null && none["run_id"]?.GetValue<string>() == "r2",
            "A04Blocks2 reflow: absent runArg picks the last run (latest)");
        check(svc.PickRun(order, "latest", out var latest) is null && latest["run_id"]?.GetValue<string>() == "r2",
            "A04Blocks2 reflow: latest picks the last run");
        check(svc.PickRun(order, "", out var emptyArg) is null && emptyArg["run_id"]?.GetValue<string>() == "r2",
            "A04Blocks2 reflow: empty runArg behaves like absent (latest)");
        check(svc.PickRun(order, "r1", out var byId) is null && byId["run_id"]?.GetValue<string>() == "r1",
            "A04Blocks2 reflow: run_id selects the matching run");
        check(svc.PickRun(order, "runs/po-1/r1-01", out var byDir) is null && byDir["run_id"]?.GetValue<string>() == "r1",
            "A04Blocks2 reflow: run_dir selects the matching run");
        check(svc.PickRun(order, "r1-01", out var byBase) is null && byBase["run_id"]?.GetValue<string>() == "r1",
            "A04Blocks2 reflow: run_dir basename selects the matching run");
        check(svc.PickRun(order, "latest", out var lastObject) is null && lastObject["run_id"]?.GetValue<string>() == "r2",
            "A04Blocks2 reflow: non-matching entries never overwrite the picked latest");

        var missing = svc.PickRun(order, "no-such-run", out _);
        check(missing is not null && !missing.Ok && missing.Error?.Code == "NF-RFL-001"
              && (missing.Error?.Message.Contains("no-such-run") ?? false),
            "A04Blocks2 reflow: unmatched run fails with NF-RFL-001 naming the run");
        var noRuns = svc.PickRun(new JsonObject(), "latest", out _);
        check(noRuns is not null && !noRuns.Ok && noRuns.Error?.Code == "NF-RFL-001"
              && (noRuns.Error?.Message.Contains("completed run") ?? false),
            "A04Blocks2 reflow: absent runs array fails with NF-RFL-001 completed run message");
        var emptyRuns = svc.PickRun(new JsonObject { ["runs"] = new JsonArray() }, null, out _);
        check(emptyRuns is not null && emptyRuns.Error?.Code == "NF-RFL-001",
            "A04Blocks2 reflow: empty runs array fails with NF-RFL-001");
        var nonArray = svc.PickRun(new JsonObject { ["runs"] = "junk" }, null, out _);
        check(nonArray is not null && nonArray.Error?.Code == "NF-RFL-001",
            "A04Blocks2 reflow: non-array runs fails with NF-RFL-001");

        var mixed = new JsonObject
        {
            ["runs"] = new JsonArray { "junk", RunRef("r9", "runs/po-1/r9-01") },
        };
        check(svc.PickRun(mixed, "r9", out var skipped) is null && skipped["run_id"]?.GetValue<string>() == "r9",
            "A04Blocks2 reflow: non-object run entries are skipped");
    }
}
