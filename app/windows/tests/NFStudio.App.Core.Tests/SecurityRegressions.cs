using System.IO.Compression;
using System.Text.Json.Nodes;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>2026-12-23 安全整改续回归（SR-05/06/10/11/13/18/21/22）。</summary>
internal static class SecurityRegressions
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            RedactionAndLogs(check);
            ReceiptAndSigning(check);
            ContentCas(check);
            ConsentGates(check);
            RootLock(check);
            JobsAndBatchCancel(check);
            ZipRollbackAndBackupRestore(check);
            MaintenancePreservesUserBackups(check);
        }
        catch (Exception ex)
        {
            check(false, "security round2 regressions crashed: " + ex.Message);
        }
    }

    private static void RedactionAndLogs(Action<bool, string> check)
    {
        // SR-10/13：脱敏覆盖 JSON 引号键、Bearer、sk-、URL 凭据、PEM 私钥。
        var leaked = "{\"api_key\":\"sk-abcdefgh12345678\",\"password\":\"p@ssw0rd\",\"Authorization\":\"Bearer abcdef0123456789\"} https://user:pass@example.com/x -----BEGIN " + "PRIVATE KEY-----ABCDEF-----END " + "PRIVATE KEY-----";
        var redacted = SecurityService.RedactText(leaked);
        check(!redacted.Contains("sk-abcdefgh12345678"), "redact sk- key");
        check(!redacted.Contains("p@ssw0rd"), "redact json password");
        check(!redacted.Contains("abcdef0123456789"), "redact bearer token");
        check(!redacted.Contains("user:pass@"), "redact url userinfo");
        check(!redacted.Contains("ABCDEF-----END"), "redact pem key");
        check(redacted.Contains("api_key"), "redact keeps key label");

        // SR-13：SafeLog 先脱敏再写，超限轮转 .1。
        var logDir = Path.Combine(AppContext.BaseDirectory, "safelog-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(logDir);
        try
        {
            var logPath = Path.Combine(logDir, "workbench-crash.log");
            SafeLog.Append(logPath, "token=SECRET-TOKEN-1", 60);
            SafeLog.Append(logPath, "Bearer abcdefghijklmnop " + new string('x', 80), 60);
            check(File.Exists(logPath + ".1"), "safe log rotates");
            check(!File.ReadAllText(logPath + ".1").Contains("SECRET-TOKEN-1"), "safe log redacts old file");
            check(!File.ReadAllText(logPath).Contains("abcdefghijklmnop"), "safe log redacts rotated line");
        }
        finally { try { Directory.Delete(logDir, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
    }

    private static void ReceiptAndSigning(Action<bool, string> check)
    {
        // SR-05/11：回执带 key_fingerprint + 只读 + 原子写；公私钥不匹配拒绝加载且不覆盖私钥。
        var rcBase = Path.Combine(AppContext.BaseDirectory, "receipt-" + Guid.NewGuid().ToString("N"));
        try
        {
            var rcHome = Path.Combine(rcBase, "home");
            var rs = new IadeReceiptService(rcHome);
            var created = rs.Create(new string('a', 64), "op", "actor");
            check(created.Ok, "receipt create ok");
            var receiptObj = created.Result as JsonObject;
            check(receiptObj?["key_fingerprint"]?.GetValue<string>()?.Length == 64, "receipt embeds key_fingerprint");
            var rpath = Path.Combine(rcHome, "iade", "receipts", receiptObj?["id"]!.GetValue<string>() + ".json");
            check((File.GetAttributes(rpath) & FileAttributes.ReadOnly) != 0, "receipt file read-only");
            check(rs.Verify(receiptObj!).Ok, "receipt verify ok after create");
            var otherHome = Path.Combine(rcBase, "other");
            _ = new IadeSigningService(otherHome).PublicKeyBase64();
            var rcPriv = Path.Combine(rcHome, "iade", "keys", "ed25519-private.pk8");
            var privBeforeMismatch = File.ReadAllBytes(rcPriv);
            File.Copy(Path.Combine(otherHome, "iade", "keys", "ed25519-public.x509"), Path.Combine(rcHome, "iade", "keys", "ed25519-public.x509"), true);
            var mismatchRefused = false;
            try { _ = new IadeSigningService(rcHome).Fingerprint(); }
            catch (InvalidOperationException) { mismatchRefused = true; }
            check(mismatchRefused, "signing mismatched keypair refused");
            check(File.ReadAllBytes(rcPriv).SequenceEqual(privBeforeMismatch), "signing mismatch keeps private key");

            // SR-05：回执自带 public_key——换钥/换机后旧回执仍可验签，且验签不生成新钥匙。
            var freshHome = Path.Combine(rcBase, "fresh");
            check(new IadeReceiptService(freshHome).Verify(receiptObj!).Ok, "receipt verifies with embedded key without local keys");
            check(!Directory.Exists(Path.Combine(freshHome, "iade", "keys")), "receipt verify creates no keys");
            var rotHome = Path.Combine(rcBase, "rotated");
            var rotService = new IadeReceiptService(rotHome);
            var rotCreated = rotService.Create(new string('b', 64), "op", "actor");
            var oldReceipt = rotCreated.Result as JsonObject;
            Directory.Delete(Path.Combine(rotHome, "iade", "keys"), true);
            _ = new IadeSigningService(rotHome).Fingerprint();
            check(rotService.Verify(oldReceipt!).Ok, "old receipt verifies after key rotation");
            var tamperedKey = (JsonObject)oldReceipt!.DeepClone();
            tamperedKey["key_fingerprint"] = new string('0', 64);
            check(!rotService.Verify(tamperedKey).Ok, "receipt tampered key fingerprint rejected");
        }
        finally
        {
            try { foreach (var f in Directory.EnumerateFiles(rcBase, "*", SearchOption.AllDirectories)) File.SetAttributes(f, FileAttributes.Normal); }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            try { Directory.Delete(rcBase, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
    }

    private static void ContentCas(Action<bool, string> check)
    {
        // SR-22：读改写按内容 CAS——磁盘已变则零写，仍旧则原子覆盖且不留临时文件。
        var dir = Path.Combine(AppContext.BaseDirectory, "cas-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        try
        {
            var path = Path.Combine(dir, "po_x.json");
            File.WriteAllText(path, "v1");
            check(!AtomicFile.WriteAllTextIfUnchanged(path, "stale", "bad"), "cas rejects stale writer");
            check(File.ReadAllText(path) == "v1", "cas conflict writes nothing");
            check(AtomicFile.WriteAllTextIfUnchanged(path, "v1", "v2"), "cas writes when unchanged");
            check(File.ReadAllText(path) == "v2", "cas replaced content");
            check(Directory.GetFiles(dir, "*.tmp").Length == 0, "cas leaves no temp files");
        }
        finally { try { Directory.Delete(dir, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
    }

    private static void ConsentGates(Action<bool, string> check)
    {
        // SR-06：service 不再写死 confirm；未显式确认一律零副作用拒绝。
        var gateHome = Path.Combine(AppContext.BaseDirectory, "consent-" + Guid.NewGuid().ToString("N"));
        var comboNo = new ComboWorkbenchService(gateHome).New("n", Array.Empty<string>(), Array.Empty<string>(), Array.Empty<string>());
        check(!comboNo.Ok && comboNo.Error?.Code == "NF-E-CONSENT", "combo new requires explicit confirm");
        var packNo = new DomainPackWizardService(gateHome).Install("pack-test");
        check(!packNo.Ok && packNo.Error?.Code == "NF-E-CONSENT", "domain pack install requires explicit confirm");
        var iadeNo = new IadeWorkspaceService(null!, gateHome).Restore("x.zip");
        check(!iadeNo.Ok && iadeNo.Error?.Code == "NF-E-CONSENT", "iade restore requires explicit confirm");
    }

    private static void RootLock(Action<bool, string> check)
    {
        // SR-18：锁用 CreateNew 原子获取；死 PID/自身可接管；新损坏锁 fail-closed。
        var lockRoot = Path.Combine(AppContext.BaseDirectory, "lock-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(lockRoot);
        try
        {
            var lockPath = Path.Combine(lockRoot, ".instance.lock");
            check(HomePaths.AcquireLock(lockRoot), "lock acquired");
            File.WriteAllText(lockPath, "{\"pid\":" + Environment.ProcessId + "}");
            check(HomePaths.AcquireLock(lockRoot), "lock reentrant for same pid");
            File.WriteAllText(lockPath, "{\"pid\":2147483647}");
            check(HomePaths.AcquireLock(lockRoot), "stale dead-pid lock replaced");
            using (var doc = System.Text.Json.JsonDocument.Parse(File.ReadAllText(lockPath)))
                check(doc.RootElement.GetProperty("pid").GetInt32() == Environment.ProcessId, "lock file carries our pid");
            File.WriteAllText(lockPath, "{bad");
            check(!HomePaths.AcquireLock(lockRoot), "corrupt fresh lock fail-closed");
            HomePaths.ReleaseLock(lockRoot);
        }
        finally { try { Directory.Delete(lockRoot, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
    }

    private static void JobsAndBatchCancel(Action<bool, string> check)
    {
        // SR-21：取消不再报 done；坏 jobs.json 先隔离保留再 Upsert。
        var jobRoot = Path.Combine(AppContext.BaseDirectory, "jobs-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(jobRoot);
        try
        {
            File.WriteAllText(Path.Combine(jobRoot, "jobs.json"), "{bad");
            var js = new JobStore(jobRoot);
            check(js.List().Count == 0 && js.LastLoadError is not null, "corrupt jobs surfaces error");
            js.Upsert(new JobRecord { Id = "job_x", Title = "t", Files = new List<string> { "a" } });
            var quarantined = Directory.GetFiles(jobRoot, "jobs.corrupt-*.json");
            check(quarantined.Length == 1 && File.ReadAllText(quarantined[0]) == "{bad", "corrupt jobs quarantined");
            check(js.List().Count == 1 && js.List()[0].Id == "job_x", "upsert after quarantine keeps new job");
        }
        finally { try { Directory.Delete(jobRoot, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }

        var batchBase = Path.Combine(AppContext.BaseDirectory, "batch-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(batchBase);
        try
        {
            var bf1 = Path.Combine(batchBase, "one.md"); var bf2 = Path.Combine(batchBase, "two.md");
            File.WriteAllText(bf1, "# one"); File.WriteAllText(bf2, "# two");
            var ctl = new BatchController(); ctl.Cancel();
            var batch = new BatchJobService(new ProductionService(null!));
            var br = batch.Run(new[] { bf1, bf2 }, Path.Combine(batchBase, "out"), ctl, 10);
            check(br.Cancelled, "batch cancel flag");
            check(br.Results.Count == 2 && br.Results.All(r => !r.Ok && r.Message == "cancelled"), "batch cancel marks pending results");
            check(File.Exists(br.ManifestPath) && File.ReadAllText(br.ManifestPath).Contains("cancelled"), "manifest records cancelled");
            var job = new JobRecord { Title = "t", OutDir = Path.Combine(batchBase, "out"), Files = new List<string> { bf1, bf2 } };
            var done = new BoardJobService(batch, new JobStore(Path.Combine(batchBase, "jobs"))).Run(job, ctl, 10);
            check(done.Status == "cancelled", "board job cancelled status");
        }
        finally { try { Directory.Delete(batchBase, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
    }

    private static void ZipRollbackAndBackupRestore(Action<bool, string> check)
    {
        var szdir = Path.Combine(Environment.CurrentDirectory, "nf-safezip2-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(szdir);
        try
        {
            File.WriteAllBytes(Path.Combine(szdir, "a.txt"), new byte[100]);
            File.WriteAllBytes(Path.Combine(szdir, "b.txt"), new byte[100]);
            var zip = szdir + ".zip";
            ZipFile.CreateFromDirectory(szdir, zip);
            var out3 = Path.Combine(szdir, "out3");
            var threw = false;
            try { SafeZip.ExtractTo(zip, out3, maxBytes: 120); } catch (InvalidOperationException) { threw = true; }
            check(threw, "safe zip byte cap rollback trigger");
            check(!Directory.Exists(out3), "safe zip failed extract rolled back");
            var bkSrc = Path.Combine(szdir, "bksrc"); Directory.CreateDirectory(bkSrc); File.WriteAllText(Path.Combine(bkSrc, "b.txt"), "bk");
            var bkZip = Path.Combine(szdir, "bk.zip"); ZipFile.CreateFromDirectory(bkSrc, bkZip);
            var bd1 = new BackupService().Restore(bkZip); var bd2 = new BackupService().Restore(bkZip);
            check(bd1 != bd2 && File.Exists(Path.Combine(bd1, "b.txt")) && File.Exists(Path.Combine(bd2, "b.txt")), "backup restore dirs unique");
            try { File.Delete(zip); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
        finally { try { Directory.Delete(szdir, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
    }

    private static void MaintenancePreservesUserBackups(Action<bool, string> check)
    {
        var root = Path.Combine(AppContext.BaseDirectory, "maint-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Path.Combine(root, "backups"));
        var old = DateTime.UtcNow.AddDays(-40);
        var userZip = Path.Combine(root, "backups", "NFStudio-user.zip");
        File.WriteAllText(userZip, "zip"); File.SetLastWriteTimeUtc(userZip, old);
        var portableDir = Path.Combine(root, "backups", "portable");
        Directory.CreateDirectory(portableDir);
        var auto = Path.Combine(portableDir, "old.json"); File.WriteAllText(auto, "x"); File.SetLastWriteTimeUtc(auto, old);
        try
        {
            HomePaths.RunMaintenance(root);
            check(File.Exists(userZip), "maintenance keeps user backups");
            check(!File.Exists(auto), "maintenance cleans old portable auto backups");
        }
        finally { try { Directory.Delete(root, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
    }
}
