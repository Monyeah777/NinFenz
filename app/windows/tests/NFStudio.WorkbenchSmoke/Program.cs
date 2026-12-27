using System.IO;
using System.Runtime.InteropServices;
using System.Diagnostics;
using System.Text;
using System.Windows.Automation;

Dpi.TryEnable();

var log = new StringBuilder();
void Log(string line) { Console.WriteLine(line); log.AppendLine(line); }

var repo = Path.GetFullPath(AppContext.BaseDirectory);
for (var i = 0; i < 8 && !File.Exists(Path.Combine(repo, "AGENTS.md")); i++)
    repo = Path.GetFullPath(Path.Combine(repo, ".."));

var exe = Environment.GetEnvironmentVariable("NF_WORKBENCH_EXE")
    ?? new[]
    {
        Path.Combine(repo, "app", "windows", "src", "NFStudio.App", "bin", "x64", "Debug", "net8.0-windows10.0.19041.0", "NFStudio.App.exe"),
        Path.Combine(repo, "app", "windows", "src", "NFStudio.App", "bin", "x64", "Release", "net8.0-windows10.0.19041.0", "NFStudio.App.exe"),
        Path.Combine(repo, "app", "windows", "src", "NFStudio.App", "bin", "Debug", "net8.0-windows10.0.19041.0", "NFStudio.App.exe")
    }.FirstOrDefault(File.Exists) ?? "";
var dll = args.Contains("preview") || args.Contains("round2")
    ? Path.Combine(Path.GetDirectoryName(Path.GetFullPath(exe))!, "nf_app_core.dll")
    : Path.Combine(repo, "app", "core", "target", "release", "nf_app_core.dll");
if (!File.Exists(exe)) { Log("missing exe: " + exe); return 1; }
if (!File.Exists(dll)) { Log("missing core dll: " + dll); return 1; }

var smokeHome = Path.Combine(repo, ".nf-logs", "workbench-smoke-" + Guid.NewGuid().ToString("N"));
if (args.Contains("projection"))
{
    var fixture = Environment.GetEnvironmentVariable("NF_SMOKE_PROJECTION_ID");
    if (!Guid.TryParseExact(fixture, "N", out var id)) return 80;
    smokeHome = Path.Combine(repo, ".nf-logs", "workbench-smoke-" + id.ToString("N"));
    if (!Directory.Exists(Path.Combine(smokeHome, "projections"))) return 81;
}
Directory.CreateDirectory(smokeHome);
var psi = new ProcessStartInfo(exe) { UseShellExecute = false };
psi.Environment["NF_CORE_DLL"] = dll;
psi.Environment["NFSTUDIO_HOME"] = smokeHome;
psi.ArgumentList.Add("--new-instance");
if (args.Contains("code")) psi.Environment["NF_WORKBENCH_CODE_SMOKE"] = "1";
using var process = Process.Start(psi) ?? throw new InvalidOperationException("start failed");
IntPtr hwnd = IntPtr.Zero;
for (var i = 0; i < 40 && hwnd == IntPtr.Zero; i++)
{
    Thread.Sleep(500);
    process.Refresh();
    hwnd = process.MainWindowHandle;
}
if (hwnd == IntPtr.Zero) { process.Kill(); Log("no hwnd"); return 2; }
var root = AutomationElement.FromHandle(hwnd);
Log("window=" + root.Current.Name);
if (args.Contains("code"))
{
    Thread.Sleep(2500);
    process.Refresh();
    if (process.HasExited) { Log("code smoke crashed: " + process.ExitCode); return 40; }
    Log("PASS code editor inline highlight");
    process.Kill();
    return 0;
}

AutomationElement? Find(PropertyCondition condition)
{
    try { return root.FindFirst(TreeScope.Descendants, condition); }
    catch (COMException)
    {
        root = AutomationElement.FromHandle(hwnd);
        return root.FindFirst(TreeScope.Descendants, condition);
    }
}
AutomationElement? ByName(string name) => Find(new PropertyCondition(AutomationElement.NameProperty, name));
AutomationElement? ById(string id) => Find(new PropertyCondition(AutomationElement.AutomationIdProperty, id));
AutomationElement? WaitFor(Func<AutomationElement?> probe, string label, int timeoutMs = 10000)
{
    var end = Environment.TickCount + timeoutMs;
    while (Environment.TickCount < end)
    {
        var found = probe();
        if (found is not null) return found;
        Thread.Sleep(200);
    }
    Log("timeout: " + label);
    return null;
}
void Invoke(AutomationElement? element, string label)
{
    if (element is null) throw new InvalidOperationException(label + " missing");
    try { element.SetFocus(); } catch { }
    ((InvokePattern)element.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
    Thread.Sleep(700);
}
string Title() => ById("WorkspaceTitle")?.Current.Name ?? "<none>";

if (args.Contains("round2"))
{
    AutomationElement Control(string id) => WaitFor(() => ById(id), id) ?? throw new InvalidOperationException(id);
    void Set(string id, string value)
    {
        ((ValuePattern)Control(id).GetCurrentPattern(ValuePattern.Pattern)).SetValue(value);
        Thread.Sleep(260);
    }
    void Click(string id) => Invoke(Control(id), id);
    string Value(string id) => ((ValuePattern)Control(id).GetCurrentPattern(ValuePattern.Pattern)).Current.Value;
    void Navigate(string label, string english)
    {
        if (ByName(label) is null && ByName(english) is null) Click("NavToggleButton");
        Invoke(WaitFor(() => ByName(label) ?? ByName(english), label), label);
    }
    string ReadStatus(string id = "StatusText") => ById(id)?.Current.Name ?? "(no status)";
    try
    {
        if (args.Contains("guide"))
        {
            if (ById("ExpertWorkbenchToggle") is null) Click("NavToggleButton");
            Click("ExpertWorkbenchToggle");
            foreach (var (navigation, field) in new[] { ("AiLedgerNav", "context_digest"), ("RebuildNav", "NF-RB-030"), ("DiffNav", "source_refs") })
            {
                Click(navigation);
                var drawer = Control("Drawer");
                ((ExpandCollapsePattern)drawer.GetCurrentPattern(ExpandCollapsePattern.Pattern)).Expand();
                Thread.Sleep(400);
                var evidence = Control("EvidenceText").Current.Name;
                if (!evidence.Contains(field) || !Control("CopyButton").Current.IsEnabled) return 85;
                Log("PASS accessible field guide " + navigation + " with " + field);
            }
            return 0;
        }
        if (args.Contains("projection"))
        {
            var graphFile = Directory.GetFiles(Path.Combine(smokeHome, "projections"), "proj_*.json").Single();
            var graphId = Path.GetFileNameWithoutExtension(graphFile);
            var before = File.ReadAllBytes(graphFile);
            if (ById("ExpertWorkbenchToggle") is null) Click("NavToggleButton");
            Click("ExpertWorkbenchToggle");
            Click("ProjectionNav");
            Set("IdBox", graphId);
            Click("LoadButton");
            TogglePattern Confirmation() => (TogglePattern)Control("ConfirmBox").GetCurrentPattern(TogglePattern.Pattern);
            Confirmation().Toggle();
            Set("IdBox", graphId + "_absent");
            if (Confirmation().Current.ToggleState != ToggleState.Off) return 82;
            Click("LoadButton");
            Confirmation().Toggle();
            Click("ReprojectButton");
            if (!before.SequenceEqual(File.ReadAllBytes(graphFile))) return 83;
            Set("IdBox", graphId);
            Click("LoadButton");
            Confirmation().Toggle();
            Click("ReprojectButton");
            if (Confirmation().Current.ToggleState != ToggleState.Off ||
                before.SequenceEqual(File.ReadAllBytes(graphFile))) return 84;
            Log("PASS switch invalidates confirmation, missing graph cannot write, fresh reviewed graph updated");
            return 0;
        }
        if (args.Contains("agent"))
        {
            Invoke(WaitFor(() => ByName("打开工作台") ?? ByName("Open workbench"), "workbench"), "workbench");
            Set("BlockText", "review this draft");
            Set("AgentGoalBox", "review");
            Click("AgentAutoButton");
            Log(ReadStatus("AgentStatus"));
            Click("AgentStepButton");
            var firstStatus = ReadStatus("AgentStatus");
            Log(firstStatus);
            if (!firstStatus.Contains("1/2") || !firstStatus.Contains("ok")) return 71;
            Click("AgentCancelButton");
            if (args.Contains("multi"))
            {
                Set("AgentGoalBox", "another goal");
                Click("AgentAutoButton");
                if (Directory.GetFiles(Path.Combine(smokeHome, "agent-runs"), "run-*.json").Length != 2) return 74;
                var history = Control("AgentHistory");
                ((ExpandCollapsePattern)history.GetCurrentPattern(ExpandCollapsePattern.Pattern)).Expand();
                Thread.Sleep(400);
                var tasks = history.FindAll(TreeScope.Descendants,
                    new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
                if (tasks.Count != 2) { Log("tasks=" + tasks.Count); return 75; }
                ((SelectionItemPattern)tasks[1].GetCurrentPattern(SelectionItemPattern.Pattern)).Select();
                Thread.Sleep(400);
                Set("BlockText", "changed input");
                Click("AgentLoadButton");
                Log(ReadStatus("AgentStatus"));
                if (Control("AgentResumeButton").Current.IsEnabled || Value("AgentGoalBox") != "review") return 76;
                Set("BlockText", "review this draft");
                Log("PASS two independent tasks and changed source refused");
            }
            Click("AgentLoadButton");
            if (Control("AgentRunButton").Current.IsEnabled) return 72;
            Click("AgentResumeButton");
            Click("AgentRunButton");
            var finalStatus = ReadStatus("AgentStatus");
            Log(finalStatus);
            if (!finalStatus.Contains("pass") || !finalStatus.Contains("2") || Control("AgentRunButton").Current.IsEnabled) return 73;
            Log("PASS agent step, pause, reload, resume, completed run disabled");
            return 0;
        }
        Invoke(WaitFor(() => ByName("直接编辑") ?? ByName("Edit directly"), "edit entry"), "edit");
        Set("TextBox", "alpha 12");
        Set("FindBox", "alpha");
        Set("ReplaceBox", "beta");
        Click("PreviewChanges");
        Log(ReadStatus());
        var list = Control("MatchList");
        AutomationElement? Row() => list.FindFirst(TreeScope.Descendants,
            new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
        if (Row() is not { } row) return 61;
        ((SelectionItemPattern)row.GetCurrentPattern(SelectionItemPattern.Pattern)).Select();
        Set("TextBox", "changed alpha");
        if (Row() is not null) return 62;
        Click("ReplaceSelection");
        if (Value("TextBox") != "changed alpha") return 63;
        Click("ReplaceAllButton");
        if (Value("TextBox") != "changed beta") return 64;
        Log("PASS changed draft clears preview and prevents stale selection");
        Click("BuildButton");
        Navigate("交付", "Deliveries");
        var rebuild = args.Contains("source");
        if (rebuild)
        {
            var consent = (TogglePattern)Control("IncludeAssembly").GetCurrentPattern(TogglePattern.Pattern);
            if (consent.Current.ToggleState != ToggleState.Off) return 68;
            consent.Toggle();
        }
        Set("FormatsBox", rebuild ? "pdf,html,json" : "md,html,json");
        Set("RootBox", smokeHome);
        Click("MakePackage");
        for (var i = 0; i < 50 && Value("ArchivePath").Length == 0; i++) Thread.Sleep(140);
        if (!File.Exists(Value("ArchivePath"))) { Log(ReadStatus()); return 65; }
        if (rebuild)
        {
            if (((TogglePattern)Control("IncludeAssembly").GetCurrentPattern(TogglePattern.Pattern)).Current.ToggleState != ToggleState.Off) return 69;
            using var archive = System.IO.Compression.ZipFile.OpenRead(Value("ArchivePath"));
            if (archive.GetEntry("result.md") != null || archive.GetEntry("assembly.json") == null) return 70;
        }
        Click("VerifyArchive");
        Log(ReadStatus());
        if (!ReadStatus().Contains("3")) return 66;
        Click("ReplayArchive");
        for (var i = 0; i < 50 && !Control("ReplayArchive").Current.IsEnabled; i++) Thread.Sleep(140);
        var status = ReadStatus();
        Log(status);
        if (!status.Contains("复现成功") && !status.Contains("Reproduced")) return 67;
        if (rebuild && !status.Contains("重新装配") && !status.Contains("Rebuilt")) return 77;
        Log("PASS three formats, verify and replay");
        return 0;
    }
    finally { if (!process.HasExited) process.CloseMainWindow(); }
}

if (args.Contains("preview"))
{
    try
    {
        var entry = WaitFor(() => ByName("直接编辑") ?? ByName("Edit directly"), "edit entry");
        if (entry is null)
        {
            foreach (AutomationElement item in root.FindAll(TreeScope.Descendants, Condition.TrueCondition))
            {
                var current = item.Current;
                if (current.ControlType == ControlType.Hyperlink || current.AutomationId is "VersionText" or "ModeText" or "PageTitleText" or "StatusText")
                    Log(current.AutomationId + " " + current.Name);
            }
            return 50;
        }
        Invoke(entry, "edit entry");
        var body = WaitFor(() => ById("TextBox"), "editor body");
        var build = WaitFor(() => ById("BuildButton"), "assemble");
        if (body is null || build is null) return 51;
        Invoke(build, "empty build");
        var warning = WaitFor(() =>
        {
            var status = ById("StatusText");
            return status?.Current.Name.Contains("NF-E-003") == true ? status : null;
        }, "diagnostic");
        if (warning is null || warning.Current.Name.StartsWith("NF-E-003")) return 52;
        Log("diagnostic=" + warning.Current.Name);
        ((ValuePattern)body.GetCurrentPattern(ValuePattern.Pattern)).SetValue("Preview sample");
        Invoke(build, "assemble draft");
        var built = WaitFor(() =>
        {
            var status = ById("StatusText");
            return status?.Current.Name.Contains("Markdown") == true ? status : null;
        }, "built");
        if (built is null) return 53;
        if (Directory.Exists(Path.Combine(smokeHome, "orders")) &&
            Directory.EnumerateFiles(Path.Combine(smokeHome, "orders"), "*.json").Any()) return 54;
        Log("PASS direct edit without an order: " + built.Current.Name);
        var version = ById("VersionText")?.Current.Name;
        Log("version=" + version);
        ((ValuePattern)body.GetCurrentPattern(ValuePattern.Pattern)).SetValue("Revised preview");
        Invoke(ById("GoToExport"), "export link");
        var destination = WaitFor(() => ById("OutDirBox"), "export destination");
        if (destination is null) return 55;
        var dir = Path.Combine(smokeHome, "output");
        ((ValuePattern)destination.GetCurrentPattern(ValuePattern.Pattern)).SetValue(dir);
        Invoke(ById("ExportButton"), "attempt stale export");
        var stale = ById("StatusText")?.Current.Name ?? "";
        Log("stale=" + stale);
        if ((!stale.Contains("历史版本") && !stale.Contains("history")) || Directory.Exists(dir)) return 56;
        Invoke(ById("RebuildButton"), "rebuild");
        Invoke(ById("ExportButton"), "export revised draft");
        var output = Path.Combine(dir, "result.md");
        if (!File.Exists(output)) { Log(ById("StatusText")?.Current.Name ?? "no result"); return 57; }
        var content = File.ReadAllText(output);
        if (!content.Contains("Revised preview") || content.Contains("Preview sample")) return 58;
        if (Directory.Exists(Path.Combine(smokeHome, "orders")) &&
            Directory.EnumerateFiles(Path.Combine(smokeHome, "orders"), "*.json").Any()) return 59;
        Log("PASS stale export blocked, revised Markdown verified on disk");
        return 0;
    }
    finally
    {
        if (!process.HasExited) process.CloseMainWindow();
    }
}

Invoke(WaitFor(() => ByName("打开工作台") ?? ByName("Open workbench") ?? ByName("工作台"), "workbench entry"), "工作台");
if (WaitFor(() => ById("WorkspaceTitle"), "WorkspaceTitle") is null) { process.Kill(); return 3; }
Log("initial=" + Title());
if (args.Contains("minimal")) { process.Kill(); Log("PASS minimal: " + exe); return 0; }

if (args.Contains("print"))
{
    Invoke(ByName("Reader"), "nav Reader");
    Thread.Sleep(800);
    var printButton = ById("PrintButton");
    if (printButton is null) { process.Kill(); Log("missing print button"); return 40; }
    Invoke(printButton, "Print…");
    AutomationElement? dialog = null;
    var deadline = Environment.TickCount + 15000;
    while (Environment.TickCount < deadline && dialog is null)
    {
        Thread.Sleep(500);
        foreach (AutomationElement window in AutomationElement.RootElement.FindAll(TreeScope.Children, Condition.TrueCondition))
        {
            var name = window.Current.Name ?? "";
            if (name.Contains("打印") || name.Contains("Print", StringComparison.OrdinalIgnoreCase))
            {
                dialog = window;
                break;
            }
        }
    }
    if (dialog is null) { process.Kill(); Log("no print dialog"); return 41; }
    Log("printDialog=" + dialog.Current.Name);
    Thread.Sleep(1500);
    var tracePath = Path.Combine(smokeHome, "print-trace.log");
    if (!File.Exists(tracePath)) { process.Kill(); Log("no print trace"); return 42; }
    var trace = File.ReadAllText(tracePath).Replace(Environment.NewLine, "; ");
    Log("printTrace=" + trace);
    if (!trace.Contains("paginate pages=") || !trace.Contains("paginate-event")) { process.Kill(); return 43; }
    var shown = 0;
    foreach (AutomationElement control in dialog.FindAll(TreeScope.Descendants, Condition.TrueCondition))
    {
        var controlName = control.Current.Name ?? "";
        if (string.IsNullOrWhiteSpace(controlName)) continue;
        Log("ctl=" + control.Current.ControlType.ProgrammaticName + "|" + controlName);
        if (++shown >= 25) break;
    }
    AutomationElement? cancel = dialog.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.NameProperty, "取消"))
        ?? dialog.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.NameProperty, "Cancel"));
    if (cancel is not null)
    {
        try { ((InvokePattern)cancel.GetCurrentPattern(InvokePattern.Pattern)).Invoke(); } catch { }
    }
    Thread.Sleep(1000);
    process.Kill();
    Log("PASS print dialog opens");
    return 0;
}

if (args.Contains("agent"))
{
    var goalBox = ById("AgentGoalBox") ?? throw new InvalidOperationException("AgentGoalBox missing");
    ((ValuePattern)goalBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue("check needle");
    var argsBox = ById("AgentArgsBox") ?? throw new InvalidOperationException("AgentArgsBox missing");
    var payload = "{\"documents\":[{\"id\":\"d1\",\"title\":\"t\",\"text\":\"hello needle\"}],\"query\":\"needle\",\"limit\":5}";
    ((ValuePattern)argsBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue(payload);
    Invoke(ById("AgentAddStepButton"), "加一步");
    Thread.Sleep(400);
    Invoke(ById("AgentPlanButton"), "生成计划");
    Thread.Sleep(800);
    var agentPlanStatus = ById("AgentStatus")?.Current.Name ?? "<none>";
    Log("agentPlan=" + agentPlanStatus);
    Invoke(ById("AgentRunButton"), "执行");
    Thread.Sleep(800);
    var agentRunStatus = ById("AgentStatus")?.Current.Name ?? "<none>";
    Log("agentRun=" + agentRunStatus);
    process.Kill();
    if (!agentPlanStatus.Contains("计划已校验") || !agentRunStatus.Contains("执行 pass")) return 30;
    Log("PASS agent composer");
    return 0;
}

if (args.Contains("p2"))
{
    Invoke(ById("PagingSampleButton"), "分页样本");
    Thread.Sleep(1000);
    var box = ById("SearchBox") ?? throw new InvalidOperationException("SearchBox missing");
    ((ValuePattern)box.GetCurrentPattern(ValuePattern.Pattern)).SetValue("NEEDLE");
    Invoke(ById("SearchButton"), "搜索");
    Thread.Sleep(800);
    Log("search1=" + (ById("LeftStatus")?.Current.Name ?? "<none>"));
    Invoke(ById("NextSearchButton"), "下一页");
    Thread.Sleep(800);
    var page2 = ById("LeftStatus")?.Current.Name ?? "<none>";
    Log("search2=" + page2);
    Invoke(ById("NextSearchButton"), "下一页2");
    Thread.Sleep(800);
    var page3 = ById("LeftStatus")?.Current.Name ?? "<none>";
    Log("search3=" + page3);
    var home = smokeHome;
    var blocksDir = Path.Combine(home, "iade", "blocks");
    if (Directory.Exists(blocksDir))
    {
        foreach (var file in Directory.EnumerateFiles(blocksDir, "*.json").ToArray()) { File.Delete(file); Log("deleted=" + file); }
    }
    var repair = "<none>";
    for (var attempt = 0; attempt < 3 && !repair.Contains("修复"); attempt++)
    {
        var repairButton = ById("RepairButton");
        if (repairButton is null) break;
        var rr = repairButton.Current.BoundingRectangle;
        Log("repair rect=" + rr + " attempt=" + attempt);
        try { Invoke(repairButton, "修复"); }
        catch { MouseClick.At((int)(rr.Left + rr.Width / 2), (int)(rr.Top + rr.Height / 2)); }
        Thread.Sleep(1200);
        repair = ById("LeftStatus")?.Current.Name ?? "<none>";
    }
    Log("repair=" + repair);
    var asset = "<none>";
    for (var attempt = 0; attempt < 3 && !asset.Contains("资产已导出"); attempt++)
    {
        var assetButton = ById("ExportAssetButton");
        if (assetButton is null) break;
        var ar = assetButton.Current.BoundingRectangle;
        Log("asset rect=" + ar + " attempt=" + attempt);
        try { Invoke(assetButton, "导出资产"); }
        catch { MouseClick.At((int)(ar.Left + ar.Width / 2), (int)(ar.Top + ar.Height / 2)); }
        Thread.Sleep(1200);
        asset = ById("LeftStatus")?.Current.Name ?? "<none>";
    }
    Log("asset=" + asset);
    Invoke(ById("VerifyAssetButton"), "验证资产");
    Thread.Sleep(800);
    var verify = ById("LeftStatus")?.Current.Name ?? "<none>";
    Log("verify=" + verify);
    process.Kill();
    if (!page2.Contains("21-40") || !page3.Contains("41-60") || !page3.Contains("末页")) return 20;
    if (!repair.Contains("修复：重建")) return 22;
    if (!asset.Contains("资产已导出")) return 21;
    if (!verify.Contains("资产验证通过")) return 23;
    Log("PASS p2 search + repair + asset + verify");
    return 0;
}

Invoke(ById("SampleButton"), "示例");
Thread.Sleep(1200);
var formalMeta = ById("FormalModuleMeta");
Log("formalModule=" + (formalMeta?.Current.Name ?? "<none>"));
if (formalMeta is null || !formalMeta.Current.Name.Contains("mod-brief")) { process.Kill(); return 5; }

Invoke(ById("AddClaimButton"), "添加 claim");
Thread.Sleep(800);
var claimList = ById("ClaimList");
var claimCount = claimList?.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem)).Count ?? 0;
Log("claims=" + claimCount + " name=" + (claimList?.Current.Name ?? "<none>"));

var evidenceToggle = ById("EvidenceToggle");
if (evidenceToggle is null) { process.Kill(); return 9; }
((TogglePattern)evidenceToggle.GetCurrentPattern(TogglePattern.Pattern)).Toggle();
Thread.Sleep(800);
var evidenceMeta = ById("FormalModuleMeta")?.Current.Name ?? "<none>";
Log("evidenceMeta=" + evidenceMeta);
if (!evidenceMeta.Contains("claim")) { process.Kill(); return 10; }

var goal = ById("AgentGoalBox");
if (goal is null) { process.Kill(); return 12; }
((ValuePattern)goal.GetCurrentPattern(ValuePattern.Pattern)).SetValue("revenue");
Invoke(ById("AgentPlanButton"), "生成计划");
Thread.Sleep(1000);
var agentStatus = ById("AgentStatus")?.Current.Name ?? "<none>";
Log("agentPlan=" + agentStatus);
if (!agentStatus.Contains("已校验")) { process.Kill(); return 13; }
Invoke(ById("AgentRunButton"), "执行");
Thread.Sleep(1000);
var agentExec = ById("AgentStatus")?.Current.Name ?? "<none>";
Log("agentExec=" + agentExec);
if (!agentExec.Contains("执行")) { process.Kill(); return 14; }

Invoke(ById("AssembleButton"), "装配并校验");
Thread.Sleep(1500);
var assembleStatus = ById("AssembleStatus")?.Current.Name ?? "<none>";
var planStatus = ById("PlanStatus")?.Current.Name ?? "<none>";
Log("assemble=" + assembleStatus);
Log("plan=" + planStatus);
if (!assembleStatus.Contains("装配") || !planStatus.Contains("L0")) { process.Kill(); return 6; }

// L1 门：装配后跑一次 L1（2026-12-14 能力补齐），要求状态栏回显 L1。
var l1Button = ById("ValidateL1Button");
if (l1Button is not null)
{
    Invoke(l1Button, "L1 校验");
    Thread.Sleep(800);
    var l1Status = ById("AssembleStatus")?.Current.Name ?? "<none>";
    Log("l1=" + l1Status);
    if (!l1Status.Contains("L1")) { process.Kill(); return 31; }
}
if (args.Contains("core")) { process.Kill(); Log("PASS core: W1-W5"); return 0; }

foreach (var preset in new[] { "Simple", "ADE", "Studio" })
{
    Invoke(ByName(preset), preset);
    var expected = "IADE · " + preset;
    var got = Title();
    Log($"{preset}: got={got} expected={expected} ok={got == expected}");
    if (got != expected) { process.Kill(); return 4; }
}

var logPath = Path.Combine(repo, ".nf-logs", "workbench-smoke.log");
Directory.CreateDirectory(Path.GetDirectoryName(logPath)!);
Invoke(ById("ThreeSourceButton"), "三源 demo");
Thread.Sleep(1500);
var demoStatus = ById("LeftStatus")?.Current.Name ?? "<none>";
Log("threeSource=" + demoStatus);
if (!demoStatus.Contains("三源 demo")) { process.Kill(); return 11; }

File.WriteAllText(logPath, log.ToString(), new UTF8Encoding(false));
process.Kill();
Log("PASS");
return 0;

static class MouseClick
{
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool SetCursorPos(int x, int y);
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern void mouse_event(uint flags, uint dx, uint dy, uint data, IntPtr extra);

    public static void At(int x, int y)
    {
        SetCursorPos(x, y);
        Thread.Sleep(50);
        mouse_event(0x0002, 0, 0, 0, IntPtr.Zero);
        Thread.Sleep(50);
        mouse_event(0x0004, 0, 0, 0, IntPtr.Zero);
    }
}

static class ClickAtHelper
{
}


static class Dpi
{
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern bool SetProcessDPIAware();
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    static extern uint GetDpiForWindow(IntPtr hwnd);

    public static void TryEnable()
    {
        try { SetProcessDPIAware(); } catch { }
    }

    public static double Scale(IntPtr hwnd)
    {
        try { return GetDpiForWindow(hwnd) / 96.0; } catch { return 1.0; }
    }
}
