using System.IO;
using System.Runtime.InteropServices;
using System.Diagnostics;
using System.Text;
using System.Windows.Automation;

var log = new StringBuilder();
void Log(string line) { Console.WriteLine(line); log.AppendLine(line); }

var repo = Path.GetFullPath(AppContext.BaseDirectory);
for (var i = 0; i < 8 && !File.Exists(Path.Combine(repo, "AGENTS.md")); i++)
    repo = Path.GetFullPath(Path.Combine(repo, ".."));

var exe = Path.Combine(repo, "app", "windows", "src", "NFStudio.App", "bin", "Debug", "net8.0-windows10.0.19041.0", "NFStudio.App.exe");
var dll = Path.Combine(repo, "app", "core", "target", "release", "nf_app_core.dll");
if (!File.Exists(exe)) { Log("missing exe: " + exe); return 1; }
if (!File.Exists(dll)) { Log("missing core dll: " + dll); return 1; }

var smokeHome = Path.Combine(repo, ".nf-logs", "workbench-smoke-home");
if (Directory.Exists(smokeHome)) Directory.Delete(smokeHome, true);
Directory.CreateDirectory(smokeHome);
var psi = new ProcessStartInfo(exe) { UseShellExecute = false };
psi.Environment["NF_CORE_DLL"] = dll;
psi.Environment["NFSTUDIO_HOME"] = smokeHome;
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
    ((InvokePattern)element.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
    Thread.Sleep(700);
}
string Title() => ById("WorkspaceTitle")?.Current.Name ?? "<none>";

Invoke(ByName("工作台"), "工作台");
if (WaitFor(() => ById("WorkspaceTitle"), "WorkspaceTitle") is null) { process.Kill(); return 3; }
Log("initial=" + Title());

Invoke(ByName("示例"), "示例");
Thread.Sleep(1200);
var formalMeta = ById("FormalModuleMeta");
Log("formalModule=" + (formalMeta?.Current.Name ?? "<none>"));
if (formalMeta is null || !formalMeta.Current.Name.Contains("mod-brief")) { process.Kill(); return 5; }

Invoke(ByName("添加 claim"), "添加 claim");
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
Invoke(ByName("生成计划"), "生成计划");
Thread.Sleep(1000);
var agentStatus = ById("AgentStatus")?.Current.Name ?? "<none>";
Log("agentPlan=" + agentStatus);
if (!agentStatus.Contains("已校验")) { process.Kill(); return 13; }
Invoke(ByName("执行"), "执行");
Thread.Sleep(1000);
var agentExec = ById("AgentStatus")?.Current.Name ?? "<none>";
Log("agentExec=" + agentExec);
if (!agentExec.Contains("执行")) { process.Kill(); return 14; }

Invoke(ByName("生成 ADE 任务"), "生成 ADE 任务");
Thread.Sleep(600);
var adeTask = ById("AdeStatus")?.Current.Name ?? "<none>";
Log("adeTask=" + adeTask);
if (!adeTask.Contains("待应用")) { process.Kill(); return 15; }
Invoke(ByName("应用 patch"), "应用 patch");
Thread.Sleep(800);
var adeApply = ById("AdeStatus")?.Current.Name ?? "<none>";
Log("adeApply=" + adeApply);
if (!adeApply.Contains("已应用")) { process.Kill(); return 16; }
Invoke(ByName("回滚"), "回滚");
Thread.Sleep(800);
var adeRollback = ById("AdeStatus")?.Current.Name ?? "<none>";
Log("adeRollback=" + adeRollback);
if (!adeRollback.Contains("已回滚")) { process.Kill(); return 17; }

Invoke(ByName("装配并校验"), "装配并校验");
Thread.Sleep(1500);
var assembleStatus = ById("AssembleStatus")?.Current.Name ?? "<none>";
var planStatus = ById("PlanStatus")?.Current.Name ?? "<none>";
Log("assemble=" + assembleStatus);
Log("plan=" + planStatus);
if (!assembleStatus.Contains("装配") || !planStatus.Contains("L0")) { process.Kill(); return 6; }

Invoke(ByName("导出 md"), "导出 md");
Thread.Sleep(1000);
var exportStatus = ById("AssembleStatus")?.Current.Name ?? "<none>";
Log("export=" + exportStatus);
if (!exportStatus.Contains("result.md")) { process.Kill(); return 7; }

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
Invoke(ByName("三源 demo"), "三源 demo");
Thread.Sleep(1500);
var demoStatus = ById("LeftStatus")?.Current.Name ?? "<none>";
Log("threeSource=" + demoStatus);
if (!demoStatus.Contains("三源 demo")) { process.Kill(); return 11; }

File.WriteAllText(logPath, log.ToString(), new UTF8Encoding(false));
process.Kill();
Log("PASS");
return 0;
