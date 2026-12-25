using System.Diagnostics;
using System.IO.Compression;
using System.Text;

namespace NFStudio.App.Core.Tests;

/// <summary>R-01 quarterly red team (2026-12-25): real hostile inputs, not a checklist.
/// REDTEAM #1 (zip slip / zip caps) and #2 (data-root boundary / junction escape).</summary>
public static class QuarterlyRedTeamTests
{
    public static void Run(Action<bool, string> check)
    {
        ZipSlipIsRejected(check);
        ZipCapsAreEnforced(check);
        DataRootBoundaryIsEnforced(check);
        DataRootJunctionEscapeIsRejected(check);
    }

    private static void CreateZip(string zipPath, params (string Name, byte[] Data)[] entries)
    {
        using var fs = new FileStream(zipPath, FileMode.CreateNew, FileAccess.ReadWrite);
        using var zip = new ZipArchive(fs, ZipArchiveMode.Create);
        foreach (var (name, data) in entries)
        {
            var entry = zip.CreateEntry(name);
            using var s = entry.Open();
            s.Write(data, 0, data.Length);
        }
    }

    private static void ZipSlipIsRejected(Action<bool, string> check)
    {
        var baseDir = Path.Combine(AppContext.BaseDirectory, "nf-r01-safezip-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(baseDir);
        try
        {
            var payload = Encoding.UTF8.GetBytes("R01-INJECTED");
            var hostileNames = new[] { "../escape.txt", "sub/../../escape.txt", "..\\escape.txt", "/escape-abs.txt", "C:\\escape-win.txt" };
            for (var i = 0; i < hostileNames.Length; i++)
            {
                var zipPath = Path.Combine(baseDir, "evil-" + i + ".zip");
                CreateZip(zipPath, (hostileNames[i], payload));
                var dest = Path.Combine(baseDir, "dest-" + i);
                var outsideTarget = Path.GetFullPath(Path.Combine(dest, hostileNames[i]));
                var threw = false;
                try { SafeZip.ExtractTo(zipPath, dest); }
                catch (Exception) { threw = true; }
                check(threw, "R-01 zip slip rejected: " + hostileNames[i]);
                check(!File.Exists(outsideTarget), "R-01 zip slip wrote nothing outside: " + hostileNames[i]);
                check(!Directory.Exists(dest) || !Directory.EnumerateFileSystemEntries(dest).Any(), "R-01 zip slip rollback clean: " + hostileNames[i]);
            }
            var goodZip = Path.Combine(baseDir, "good.zip");
            CreateZip(goodZip, ("sub/ok.txt", payload));
            var goodDest = Path.Combine(baseDir, "good-dest");
            SafeZip.ExtractTo(goodZip, goodDest);
            check(File.ReadAllText(Path.Combine(goodDest, "sub", "ok.txt")) == "R01-INJECTED", "R-01 safe zip still extracts a normal entry");
        }
        finally { try { Directory.Delete(baseDir, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
    }

    private static void ZipCapsAreEnforced(Action<bool, string> check)
    {
        var baseDir = Path.Combine(AppContext.BaseDirectory, "nf-r01-zipcaps-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(baseDir);
        try
        {
            var one = new byte[] { 1 };
            var many = Path.Combine(baseDir, "many.zip");
            CreateZip(many, ("a.txt", one), ("b.txt", one), ("c.txt", one));
            var destCount = Path.Combine(baseDir, "dest-count");
            var threw = false;
            try { SafeZip.ExtractTo(many, destCount, maxEntries: 2); }
            catch (Exception) { threw = true; }
            check(threw, "R-01 zip entry-count cap rejects");
            check(!Directory.Exists(destCount) || !Directory.EnumerateFileSystemEntries(destCount).Any(), "R-01 zip entry-count cap rollback clean");

            var bomb = Path.Combine(baseDir, "bomb.zip");
            CreateZip(bomb, ("bomb.bin", new byte[4 * 1024 * 1024]));
            var destRatio = Path.Combine(baseDir, "dest-ratio");
            threw = false;
            try { SafeZip.ExtractTo(bomb, destRatio); }
            catch (Exception) { threw = true; }
            check(threw, "R-01 zip compression-ratio bomb rejects");
            check(!Directory.Exists(destRatio) || !Directory.EnumerateFileSystemEntries(destRatio).Any(), "R-01 zip ratio cap rollback clean");
        }
        finally { try { Directory.Delete(baseDir, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
    }

    private static void DataRootBoundaryIsEnforced(Action<bool, string> check)
    {
        var root = Path.Combine(AppContext.BaseDirectory, "nf-r01-root-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try
        {
            check(DataRootPath.IsInside(root, Path.Combine(root, "data", "a.txt")), "R-01 data root accepts a real child");
            check(!DataRootPath.IsInside(root, root), "R-01 data root rejects the root itself");
            check(!DataRootPath.IsInside(root, root + "-evil" + Path.DirectorySeparatorChar + "a.txt"), "R-01 data root rejects sibling-prefix escape");
            check(!DataRootPath.IsInside(root, Path.Combine(root, "..", "outside.txt")), "R-01 data root rejects .. traversal");
            check(!DataRootPath.IsInside(root, Path.Combine(root, "data", "..", "..", "outside.txt")), "R-01 data root rejects nested .. traversal");
        }
        finally { try { Directory.Delete(root, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); } }
    }

    private static void DataRootJunctionEscapeIsRejected(Action<bool, string> check)
    {
        var baseDir = Path.Combine(AppContext.BaseDirectory, "nf-r01-junction-" + Guid.NewGuid().ToString("N"));
        var root = Path.Combine(baseDir, "root");
        var outside = Path.Combine(baseDir, "outside");
        var link = Path.Combine(root, "link");
        Directory.CreateDirectory(root);
        Directory.CreateDirectory(outside);
        File.WriteAllText(Path.Combine(outside, "secret.txt"), "outside");
        try
        {
            if (!TryCreateJunction(link, outside))
            {
                Console.WriteLine("R-01 junction probe skipped: mklink /J unavailable");
                return;
            }
            var candidate = Path.Combine(link, "secret.txt");
            check(File.Exists(candidate), "R-01 junction probe target is reachable through the link");
            check(!DataRootPath.IsInside(root, candidate), "R-01 junction escape is not inside the data root");
        }
        finally
        {
            try { if (Directory.Exists(link)) Directory.Delete(link); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            try { Directory.Delete(baseDir, true); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
    }

    private static bool TryCreateJunction(string link, string target)
    {
        try
        {
            var psi = new ProcessStartInfo("cmd.exe") { UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true, CreateNoWindow = true };
            psi.ArgumentList.Add("/d");
            psi.ArgumentList.Add("/c");
            psi.ArgumentList.Add("mklink");
            psi.ArgumentList.Add("/J");
            psi.ArgumentList.Add(link);
            psi.ArgumentList.Add(target);
            using var p = Process.Start(psi);
            if (p is null) return false;
            p.WaitForExit(10000);
            return p.ExitCode == 0 && Directory.Exists(link);
        }
        catch (Exception) { return false; }
    }
}
