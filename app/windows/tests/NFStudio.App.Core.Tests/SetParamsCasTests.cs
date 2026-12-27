using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>setparams-cas：C# OrderFileLock 与 Python nf-file-lock/1 同协议；SetParams 锁内读时 digest/revision CAS，旧快照零写。</summary>
internal static class SetParamsCasTests
{
    private static JsonObject Obj(string json) => JsonNode.Parse(json)!.AsObject();

    private static JsonObject ParamsSchema() =>
        Obj("""{"type":"object","additionalProperties":false,"properties":{"tone":{"type":"string","enum":["formal","friendly"],"default":"formal"},"max_words":{"type":"integer","minimum":300,"maximum":5000,"default":1200}},"required":["tone"]}""");

    public static void Run(Action<bool, string> check)
    {
        LockProtocol(check);
        OrderViewModelPassesVersion(check);
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "setparams-cas native core load: " + loadErr);
            return;
        }
        RunWithCore(check, client);
    }

    private static void LockProtocol(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("setparams-lock");
        try
        {
            var orders = Path.Combine(home, "orders");
            var held = OrderFileLock.TryAcquire(orders, "po_lockprot", out var noBusy);
            check(held is not null && noBusy.Length == 0, "setparams.lock acquire creates lock");
            if (held is null) return;
            var lockPath = Path.Combine(orders, "po_lockprot.lock");
            check(File.Exists(lockPath), "setparams.lock file lives at orders/<id>.lock");
            using (var doc = JsonDocument.Parse(File.ReadAllText(lockPath)))
            {
                var root = doc.RootElement;
                check(root.GetProperty("format").GetString() == "nf-file-lock/1", "setparams.lock format=nf-file-lock/1");
                check(root.GetProperty("lock_id").GetString() == held.LockId && (held.LockId?.Length ?? 0) == 32, "setparams.lock carries owner token lock_id");
                check(root.GetProperty("pid").GetInt32() == Environment.ProcessId, "setparams.lock carries pid");
                check(root.GetProperty("host").GetString() == Environment.MachineName, "setparams.lock carries host");
                check(root.GetProperty("lease_seconds").GetDouble() == 86400 && root.GetProperty("expires_at").GetDouble() > root.GetProperty("acquired_at").GetDouble(), "setparams.lock lease/expires_at metadata");
            }
            var blocked = OrderFileLock.TryAcquire(orders, "po_lockprot", out var busy);
            check(blocked is null && busy.Contains("po_lockprot.lock", StringComparison.Ordinal), "setparams.lock live owner blocks second acquirer");
            blocked?.Dispose();
            held.Dispose();
            check(!File.Exists(lockPath) && !File.Exists(lockPath + ".guard"), "setparams.lock release removes own lock + guard");

            var own = OrderFileLock.TryAcquire(orders, "po_foreign", out _);
            check(own is not null, "setparams.lock acquire for token ownership test");
            if (own is not null)
            {
                var foreignPath = Path.Combine(orders, "po_foreign.lock");
                File.WriteAllText(foreignPath, "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"someone-else\",\"pid\":" + Environment.ProcessId + ",\"host\":\"" + Environment.MachineName + "\",\"acquired_at\":1,\"lease_seconds\":86400,\"expires_at\":4102444800}");
                own.Dispose();
                check(File.Exists(foreignPath), "setparams.lock owner token mismatch keeps foreign lock");
                File.Delete(foreignPath);
            }

            var legacyPath = Path.Combine(orders, "po_legacy.lock");
            File.WriteAllText(legacyPath, "{\"pid\":" + Environment.ProcessId + ",\"at\":\"x\"}");
            var legacyBusy = OrderFileLock.TryAcquire(orders, "po_legacy", out _);
            check(legacyBusy is null && File.Exists(legacyPath), "setparams.lock legacy live pid blocks without deletion");
            legacyBusy?.Dispose();
            File.WriteAllText(legacyPath, "{\"pid\":2147483647,\"at\":\"x\"}");
            var legacyReclaimed = OrderFileLock.TryAcquire(orders, "po_legacy", out _);
            check(legacyReclaimed is not null, "setparams.lock legacy dead pid reclaimed");
            legacyReclaimed?.Dispose();
            check(!File.Exists(legacyPath), "setparams.lock legacy lock removed after release");

            var deadPath = Path.Combine(orders, "po_dead.lock");
            File.WriteAllText(deadPath, "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"dead\",\"pid\":2147483647,\"host\":\"" + Environment.MachineName + "\",\"acquired_at\":1,\"lease_seconds\":86400,\"expires_at\":4102444800}");
            var deadReclaimed = OrderFileLock.TryAcquire(orders, "po_dead", out _);
            check(deadReclaimed is not null, "setparams.lock same-host dead pid nf-file-lock/1 reclaimed before lease expiry");
            deadReclaimed?.Dispose();
            check(!File.Exists(deadPath), "setparams.lock dead-pid lock removed after release");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    private static void OrderViewModelPassesVersion(Action<bool, string> check)
    {
        var path = "/mem/po_setparams-vm.json";
        var digest = CoreTestSupport.Hex('b');
        var detail = OrderDetailView.From(OrderParser.Parse(OrderTestData.ValidOrder("draft")), path, digest);
        var fake = new FakeOrdersService { DetailResult = OrderDetailResult.Success(detail) };
        var vm = new OrderDetailViewModel(fake);
        vm.Load(path);
        var inputs = new[] { OrderParamInput.ForJson("depth", "3") };
        check(vm.RequestSaveParams(detail.Id.Value, inputs), "setparams-cas detail VM accepts save request");
        check(vm.PendingSave is not null && vm.PendingSave.ExpectedRevision == detail.Revision && vm.PendingSave.ExpectedDigest == digest,
            "setparams-cas detail VM captures loaded revision + digest before confirm");
        vm.ConfirmSaveParams();
        check(fake.SaveParamRequests.Count == 1 && fake.SaveParamRequests[0].ExpectedRevision == detail.Revision && fake.SaveParamRequests[0].ExpectedDigest == digest,
            "setparams-cas detail VM passes read-time revision + digest to IOrdersService.SaveOrderParams");
    }

    private static void RunWithCore(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("setparams-cas");
        try
        {
            var svc = new ProductionOrderService(client, home);
            CoreTestSupport.WriteJson(Path.Combine(home, "recipes", "rcp-cas.json"),
                new JsonObject { ["id"] = "rcp-cas", ["version"] = "1.0.0", ["parameter_schema"] = ParamsSchema() });
            var made = svc.CreateDraft("CAS order", "longform");
            var path = made.Result?["path"]?.GetValue<string>() ?? "";
            check(made.Ok && path.Length > 0, "setparams-cas draft created [" + made.Error?.Code + "]");
            if (!made.Ok || path.Length == 0) return;
            var doc = CoreTestSupport.ReadObject(path);
            doc["recipe"] = new JsonObject { ["id"] = "rcp-cas", ["version"] = "1.0.0", ["digest"] = CoreTestSupport.Hex('d') };
            CoreTestSupport.WriteJson(path, doc);
            var id = Path.GetFileNameWithoutExtension(path);
            var detail = svc.ReadOrderDetail(path);
            check(detail.Ok && detail.View is not null, "setparams-cas detail read [" + detail.Error?.Code + "]");
            if (!detail.Ok || detail.View is null) return;
            var readRev = detail.View.Revision;
            var readDigest = detail.View.CanonicalDigest;
            check(readDigest.Length == 64, "setparams-cas detail carries canonical digest");
            var first = svc.SetParams(id, new JsonObject { ["tone"] = "formal", ["max_words"] = 1500 }, readRev, readDigest);
            check(first.Ok, "setparams-cas matching read version saves [" + first.Error?.Code + " " + first.Error?.Message + "]");
            var firstBytes = File.ReadAllText(path);
            var afterFirst = svc.ReadOrderDetail(path);
            check(afterFirst.Ok && afterFirst.View is not null && afterFirst.View.CanonicalDigest != readDigest,
                "setparams-cas same-revision save changes content digest");

            var staleDigest = svc.SetParams(id, new JsonObject { ["tone"] = "friendly" }, readRev, readDigest);
            check(!staleDigest.Ok && staleDigest.Error?.Code == "NF-ORD-004" && staleDigest.Exit == 3,
                "setparams-cas stale digest rejected NF-ORD-004 exit 3 (got " + staleDigest.Error?.Code + "/" + staleDigest.Exit + ")");
            check(File.ReadAllText(path) == firstBytes, "setparams-cas stale digest zero write (bytes unchanged)");

            var staleRev = svc.SetParams(id, new JsonObject { ["tone"] = "friendly" }, readRev - 1, null);
            check(!staleRev.Ok && staleRev.Error?.Code == "NF-ORD-004" && staleRev.Exit == 3,
                "setparams-cas stale revision rejected NF-ORD-004 exit 3 (got " + staleRev.Error?.Code + "/" + staleRev.Exit + ")");
            check(File.ReadAllText(path) == firstBytes, "setparams-cas stale revision zero write (bytes unchanged)");

            var hold = OrderFileLock.TryAcquire(svc.Root, id, out _);
            check(hold is not null, "setparams-cas test holds the same order lock path");
            if (hold is not null)
            {
                var locked = svc.SetParams(id, new JsonObject { ["tone"] = "friendly" });
                check(!locked.Ok && locked.Error?.Code == "NF-ORD-008" && locked.Exit == 2,
                    "setparams-cas SetParams honours order lock NF-ORD-008 (got " + locked.Error?.Code + ")");
                check(File.ReadAllText(path) == firstBytes, "setparams-cas lock-busy zero write");
                check(File.Exists(Path.Combine(svc.Root, id + ".lock")), "setparams-cas lock-busy keeps owner lock");
                hold.Dispose();
            }

            var crashedPath = Path.Combine(svc.Root, id + ".lock");
            File.WriteAllText(crashedPath, "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"crashed\",\"pid\":2147483647,\"host\":\"" + Environment.MachineName + "\",\"acquired_at\":1,\"lease_seconds\":86400,\"expires_at\":4102444800}");
            var afterDead = svc.SetParams(id, new JsonObject { ["tone"] = "friendly" });
            check(afterDead.Ok, "setparams-cas dead-owner lock reclaimed and save succeeds [" + afterDead.Error?.Code + "]");
            check(!File.Exists(crashedPath), "setparams-cas lock file removed after write");

            var afterDeadDetail = svc.ReadOrderDetail(path);
            check(afterDeadDetail.Ok && afterDeadDetail.View is not null, "setparams-cas detail after write");
            if (!afterDeadDetail.Ok || afterDeadDetail.View is null) return;
            var bytesBeforeSave = File.ReadAllText(path);
            var viaWriteStale = svc.SaveOrderParams(id, new[] { OrderParamInput.ForEnum("tone", "formal") }, afterDeadDetail.View.Revision, readDigest);
            check(!viaWriteStale.Ok && viaWriteStale.Error?.Code == "NF-ORD-004" && File.ReadAllText(path) == bytesBeforeSave,
                "setparams-cas SaveOrderParams forwards stale digest and writes nothing");
            var viaWriteOk = svc.SaveOrderParams(id, new[] { OrderParamInput.ForEnum("tone", "formal") }, afterDeadDetail.View.Revision, afterDeadDetail.View.CanonicalDigest);
            check(viaWriteOk.Ok, "setparams-cas SaveOrderParams forwards matching revision + digest [" + viaWriteOk.Error?.Code + "]");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }
}
