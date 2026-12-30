using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Windows.Automation;

internal static class BatchBoardSmoke
{
    public static int Run(ProcessStartInfo start)
    {
        var home = Path.Combine(Environment.GetEnvironmentVariable("NF_UI_TEST_ROOT") ?? Path.GetTempPath(), "nf-board-" + Guid.NewGuid().ToString("N"));
        var input = Path.Combine(home, "input");
        var output = Path.Combine(home, "output");
        Directory.CreateDirectory(input);
        Directory.CreateDirectory(Path.Combine(home, "state"));
        File.WriteAllText(Path.Combine(home, "state", "legacy-migrated.txt"), "isolated UI test");
        File.WriteAllText(Path.Combine(input, "alpha.md"), "# Alpha\n\nalpha material");
        File.WriteAllText(Path.Combine(input, "beta.md"), "# Beta\n\nbeta material");
        start.Environment["NFSTUDIO_HOME"] = home;
        Console.WriteLine("Board smoke data: " + home);
        using var process = Process.Start(start) ?? throw new InvalidOperationException("Application did not start.");
        try
        {
            Until(() => { process.Refresh(); return process.MainWindowHandle != IntPtr.Zero; }, "application window");
            var root = AutomationElement.FromHandle(process.MainWindowHandle);
            OpenExpertNavigation(root);
            Invoke(Find(root, "BoardNav"));
            Until(() => Find(root, "InputBox") is not null, "board inputs");
            SetValue(Find(root, "InputBox"), input);
            SetValue(Find(root, "OutBox"), output);
            Invoke(ByName(root, "Queue job"));
            Until(() => CompletedJobs(home).Length == 1, "first batch completion");
            var first = CompletedJobs(home)[0];
            Require(first.GetProperty("Status").GetString() == "done", "first batch succeeds");
            var manifest = first.GetProperty("Manifest").GetString() ?? "";
            var savedManifest = File.ReadAllText(manifest);
            Require(Directory.GetFiles(output, "result.md", SearchOption.AllDirectories).Length == 2, "two artifacts survive");
            Until(() => Find(root, "StatusText")?.Current.Name.Contains("done") == true, "UI completion status");
            Invoke(ByName(root, "Queue job"));
            Until(() => CompletedJobs(home).Length == 2, "second batch completion");
            Require(File.ReadAllText(manifest) == savedManifest && Directory.GetFiles(output, "result.md", SearchOption.AllDirectories).Length == 4,
                "another run preserves previous artifacts and manifest");
            Until(() => Find(root, "JobList")?.FindAll(TreeScope.Children, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem)).Count == 2,
                "job list refresh");
            SelectLatest(root);
            File.WriteAllText(Path.Combine(input, "alpha.md"), "# Changed\n\nchanged material");
            Invoke(ByName(root, "Replay"));
            Until(() => CompletedJobs(home).Length == 3, "replay completion");
            var replay = CompletedJobs(home)[0];
            Require(replay.GetProperty("Status").GetString() == "partial", "changed source is a replay failure");
            var results = replay.GetProperty("Results").EnumerateArray().ToArray();
            Require(results.Length == 2 && results.Count(item => item.GetProperty("Ok").GetBoolean()) == 1, "unchanged input still replays");
            Require(File.ReadAllText(manifest) == savedManifest, "replay preserves the original manifest");
            Until(() => Find(root, "JobList")?.FindAll(TreeScope.Children, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem)).Count == 3,
                "replay list refresh");
            SelectLatest(root);
            Invoke(Find(root, "RetryFailedButton"));
            Until(() => CompletedJobs(home).Length == 4, "retry completion");
            var retry = CompletedJobs(home)[0];
            Require(retry.GetProperty("Status").GetString() == "failed" && retry.GetProperty("Results").GetArrayLength() == 1,
                "retry only attempts the rejected source and preserves its version");
            var artifact = results.Single(item => item.GetProperty("Ok").GetBoolean()).GetProperty("OutputPath").GetString()!;
            VerifyExport(root, artifact);
            Console.WriteLine("PASS: Windows Board batch / retained history / changed-source replay and retry / export verification");
            return 0;
        }
        catch (Exception ex) { Console.Error.WriteLine("FAIL: " + ex); return 1; }
        finally
        {
            if (!process.HasExited && (!process.CloseMainWindow() || !process.WaitForExit(5000))) process.Kill(entireProcessTree: true);
        }
    }

    private static void OpenExpertNavigation(AutomationElement root)
    {
        if (Find(root, "BoardNav") is not null) return;
        Until(() => Find(root, "ExpertWorkbenchToggle") is not null || Find(root, "NavToggleButton") is not null, "shell ready");
        if (Find(root, "ExpertWorkbenchToggle") is null) Invoke(Find(root, "NavToggleButton"));
        Until(() => Find(root, "ExpertWorkbenchToggle") is not null, "navigation expanded");
        Invoke(Find(root, "ExpertWorkbenchToggle"));
        Until(() => Find(root, "BoardNav") is not null, "expert navigation");
    }

    private static void SelectLatest(AutomationElement root)
    {
        var row = Find(root, "JobList")?.FindFirst(TreeScope.Children, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
        ((SelectionItemPattern)(row ?? throw new InvalidOperationException("Job row missing")).GetCurrentPattern(SelectionItemPattern.Pattern)).Select();
    }

    private static void VerifyExport(AutomationElement root, string path)
    {
        var timestamp = File.GetLastWriteTimeUtc(path);
        var digest = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();
        OpenExpertNavigation(root);
        Invoke(ByName(root, "Export"));
        Until(() => Find(root, "VerifyButton") is not null, "export page");
        SetValue(Find(root, "OutDirBox"), Path.GetDirectoryName(path)!);
        Invoke(Find(root, "VerifyButton"));
        Until(() => Find(root, "StatusText")?.Current.Name.Contains(digest[..12]) == true, "verified output digest");
        Require(Find(root, "StatusText")!.Current.Name.Contains("result.pdf") && File.GetLastWriteTimeUtc(path) == timestamp,
            "verification reports other formats without rewriting the artifact");
    }

    private static AutomationElement? Find(AutomationElement root, string id) => root.FindFirst(TreeScope.Descendants,
        new PropertyCondition(AutomationElement.AutomationIdProperty, id));

    private static AutomationElement? ByName(AutomationElement root, string name) => root.FindFirst(TreeScope.Descendants,
        new AndCondition(new PropertyCondition(AutomationElement.NameProperty, name), new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button)));

    private static void Invoke(AutomationElement? element)
    {
        if (element is null) throw new InvalidOperationException("Button missing.");
        ((InvokePattern)element.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
    }

    private static void SetValue(AutomationElement? element, string value) =>
        ((ValuePattern)(element ?? throw new InvalidOperationException("Input missing.")).GetCurrentPattern(ValuePattern.Pattern)).SetValue(value);

    private static void Until(Func<bool> condition, string label)
    {
        var timer = Stopwatch.StartNew();
        while (timer.Elapsed < TimeSpan.FromSeconds(30))
        {
            if (condition()) return;
            Thread.Sleep(100);
        }
        throw new TimeoutException(label);
    }

    private static JsonElement[] CompletedJobs(string home)
    {
        var file = Path.Combine(home, "jobs.json");
        if (!File.Exists(file)) return Array.Empty<JsonElement>();
        using var stream = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
        using var json = JsonDocument.Parse(stream);
        return json.RootElement.EnumerateArray().Where(job => job.GetProperty("Status").GetString() is "done" or "partial" or "failed")
            .Select(job => job.Clone()).ToArray();
    }

    private static void Require(bool condition, string label)
    {
        if (!condition) throw new InvalidOperationException(label);
        Console.WriteLine("ok: " + label);
    }
}
