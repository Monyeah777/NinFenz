using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>coverage-gaps：OrderFileLock 的 guard 忙/陈旧回收、各代锁格式的 stale 判据、以及“非本 owner 内容绝不删除”边界。</summary>
internal static class OrderFileLockBoundaryTests
{
    public static void Run(Action<bool, string> check)
    {
        try { GuardAndStaleFormats(check); } catch (Exception ex) { check(false, "order.lock.boundary guard/stale crashed: " + ex.Message); }
        try { OwnsLockFormatBranches(check); } catch (Exception ex) { check(false, "order.lock.boundary owner crashed: " + ex.Message); }
    }

    private static void GuardAndStaleFormats(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("order-lock-boundary");
        try
        {
            var orders = Path.Combine(home, "orders");
            Directory.CreateDirectory(orders);

            // 陈旧 guard（>10s）是可回收的短命互斥文件；回收后本次加锁必须成功且不遗留 guard。
            var staleGuardId = "po_staleguard";
            var staleGuard = Path.Combine(orders, staleGuardId + ".lock.guard");
            File.WriteAllText(staleGuard, "{}");
            File.SetLastWriteTimeUtc(staleGuard, DateTime.UtcNow.AddSeconds(-30));
            var afterStale = OrderFileLock.TryAcquire(orders, staleGuardId, out var staleBusy);
            check(afterStale is not null && staleBusy == "", "order.lock.boundary stale guard is reclaimed");
            check(afterStale is not null && File.Exists(Path.Combine(orders, staleGuardId + ".lock")) && !File.Exists(staleGuard), "order.lock.boundary reclaimed guard creates owned lock and clears guard");
            afterStale?.Dispose();
            check(!File.Exists(Path.Combine(orders, staleGuardId + ".lock")), "order.lock.boundary lock after stale-guard reclaim is disposable");

            // 新鲜 guard 视为另一个写者正在临界区：timeout=0 语义下等待到约 2s 截止并返回 busy，不创建锁。
            var busyGuardId = "po_busyguard";
            var busyGuard = Path.Combine(orders, busyGuardId + ".lock.guard");
            File.WriteAllText(busyGuard, "{}");
            var started = DateTime.UtcNow;
            var blocked = OrderFileLock.TryAcquire(orders, busyGuardId, out var guardBusy);
            check(blocked is null && guardBusy.StartsWith("guard busy:", StringComparison.Ordinal) && !File.Exists(Path.Combine(orders, busyGuardId + ".lock")),
                "order.lock.boundary fresh guard makes TryAcquire return guard-busy without a lock file");
            check((DateTime.UtcNow - started).TotalSeconds >= 1.5, "order.lock.boundary fresh guard wait honours retry deadline");
            File.Delete(busyGuard);

            var other = "OTHER-HOST-" + Guid.NewGuid().ToString("N");
            var lockPath = Path.Combine(orders, "po_staleformats.lock");
            var cases = new (string Name, string Json, bool Old, bool Reclaim)[]
            {
                ("fresh non-object", "[]", false, false),
                ("old non-object", "[]", true, true),
                ("fresh corrupt json", "{bad", false, false),
                ("old corrupt json", "{bad", true, true),
                ("fresh missing format", "{}", false, false),
                ("old missing format", "{}", true, true),
                ("old wrong format", "{\"format\":\"nf-file-lock/2\",\"lock_id\":\"x\",\"pid\":123,\"expires_at\":4102444800}", true, true),
                ("old empty lock_id", "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"\",\"pid\":123,\"expires_at\":4102444800}", true, true),
                ("old non-int pid", "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"x\",\"pid\":\"123\",\"expires_at\":4102444800}", true, true),
                ("old non-number expires", "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"x\",\"pid\":123,\"expires_at\":\"soon\"}", true, true),
                ("expired lease", "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"x\",\"pid\":123,\"host\":\"" + other + "\",\"expires_at\":0}", false, true),
                ("foreign host future lease", "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"x\",\"pid\":123,\"host\":\"" + other + "\",\"expires_at\":4102444800}", true, false),
                ("missing host future lease", "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"x\",\"pid\":123,\"expires_at\":4102444800}", false, false),
                ("non-string host future lease", "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"x\",\"pid\":123,\"host\":7,\"expires_at\":4102444800}", false, false),
                ("same host dead pid future lease", "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"x\",\"pid\":2147483647,\"host\":\"" + Environment.MachineName.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\",\"expires_at\":4102444800}", false, true),
            };
            foreach (var (name, json, old, reclaim) in cases)
            {
                File.WriteAllText(lockPath, json);
                File.SetLastWriteTimeUtc(lockPath, old ? DateTime.UtcNow.AddMinutes(-2) : DateTime.UtcNow);
                var got = OrderFileLock.TryAcquire(orders, "po_staleformats", out var busy);
                if (reclaim)
                {
                    check(got is not null && busy == "", "order.lock.boundary " + name + " is reclaimed");
                    got?.Dispose();
                    check(!File.Exists(lockPath), "order.lock.boundary " + name + " leaves a disposable lock");
                }
                else
                {
                    check(got is null && busy.StartsWith("lock=", StringComparison.Ordinal) && File.Exists(lockPath), "order.lock.boundary " + name + " stays busy and preserved");
                    got?.Dispose();
                    File.Delete(lockPath);
                }
                if (File.Exists(lockPath + ".guard")) File.Delete(lockPath + ".guard");
            }
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    // Dispose 只删 lock_id 属于自己的锁；锁文件被替换成非法格式/别人的 owner 时零删。
    private static void OwnsLockFormatBranches(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("order-lock-owner");
        try
        {
            var orders = Path.Combine(home, "orders");
            var lockPath = Path.Combine(orders, "po_ownerdown.lock");
            var variants = new (string Name, Func<string, string> Json)[]
            {
                ("non-object", _ => "[]"),
                ("corrupt json", _ => "{bad"),
                ("wrong format", id => "{\"format\":\"nf-file-lock/2\",\"lock_id\":\"" + id + "\"}"),
                ("foreign lock_id", _ => "{\"format\":\"nf-file-lock/1\",\"lock_id\":\"someone-else\"}"),
                ("non-string lock_id", _ => "{\"format\":\"nf-file-lock/1\",\"lock_id\":7}"),
            };
            foreach (var (name, json) in variants)
            {
                var held = OrderFileLock.TryAcquire(orders, "po_ownerdown", out _);
                if (held is null || held.LockId is null) { check(false, "order.lock.boundary acquire for " + name); continue; }
                File.WriteAllText(lockPath, json(held.LockId));
                held.Dispose();
                check(File.Exists(lockPath), "order.lock.boundary Dispose keeps lock when on-disk content is " + name);
                check(!File.Exists(lockPath + ".guard"), "order.lock.boundary Dispose releases its guard for " + name);
                File.Delete(lockPath);
            }
        }
        finally { CoreTestSupport.TryDelete(home); }
    }
}