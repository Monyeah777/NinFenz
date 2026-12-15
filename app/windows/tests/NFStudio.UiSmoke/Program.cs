using System.Diagnostics;
using System.IO;
using System.Windows.Automation;

var repo = Path.GetFullPath(AppContext.BaseDirectory);
for (var i = 0; i < 8 && !File.Exists(Path.Combine(repo, "AGENTS.md")); i++)
    repo = Path.GetFullPath(Path.Combine(repo, ".."));
var configuration = Environment.GetEnvironmentVariable("NF_UI_CONFIG") ?? "Release";
var exe = Environment.GetEnvironmentVariable("NF_UI_EXE")
    ?? Path.Combine(repo, "app", "windows", "src", "NFStudio.App", "bin", "x64", configuration, "net8.0-windows10.0.19041.0", "NFStudio.App.exe");
if (!File.Exists(exe)) { Console.WriteLine("missing exe: " + exe); return 1; }
var psi = new ProcessStartInfo(exe) { UseShellExecute = false };
psi.Environment["NF_CORE_DLL"] = Environment.GetEnvironmentVariable("NF_CORE_DLL")
    ?? Path.Combine(repo, "app", "core", "target", "release", "nf_app_core.dll");
using var process = Process.Start(psi) ?? throw new InvalidOperationException("start failed");
IntPtr hwnd = IntPtr.Zero;
for (var i = 0; i < 30 && hwnd == IntPtr.Zero; i++)
{
    Thread.Sleep(500);
    process.Refresh();
    hwnd = process.MainWindowHandle;
}
Console.WriteLine($"hwnd={hwnd}");
if (hwnd == IntPtr.Zero) { process.Kill(); return 2; }
var root = AutomationElement.FromHandle(hwnd);
Console.WriteLine("window=" + root.Current.Name);

AutomationElement? ById(string id) => root.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.AutomationIdProperty, id));
AutomationElement? ByName(string name) => root.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.NameProperty, name));
void Invoke(AutomationElement element, string label)
{
    try { element.SetFocus(); } catch { }
    ((InvokePattern)element.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
    Thread.Sleep(700);
}
string Status(string id) => ById(id)?.Current.Name ?? "";
var failures = new List<string>();
void Check(bool ok, string label)
{
    if (!ok) failures.Add(label);
    Console.WriteLine(label + "=" + (ok ? "ok" : "FAIL"));
}

Check(ById("ModeBox") is not null, "shell:modeBox");
Check(ByName("New Window") is not null, "shell:newWindow");

// Expert 模式下应可见的导航（Validate 由审计面开关控制，默认必须不可见）。
foreach (var nav in new[] { "Search", "Commands", "Library", "Orders", "Import", "Editor", "Reader", "Outline", "Blocks", "Export", "Batch", "Recipes", "Packs", "工作台", "IADE", "Merge", "Incremental", "AI", "Translate", "Agent", "CCOS", "Board", "Perf", "Style", "Share", "Backup", "Settings" })
    Check(ByName(nav) is not null, "nav:" + nav);
Check(ByName("Validate") is null, "nav:Validate hidden by default");

// 先造数据：示例导入 → 装配，供 Reader/Outline 有正文。
var importNav = ByName("Import");
if (importNav is not null)
{
    Invoke(importNav, "nav Import");
    var sample = ById("SampleButton");
    if (sample is not null) Invoke(sample, "SampleButton");
    Check(Status("StatusText").Contains("已导入"), "import:sample");
}
var editorNav = ByName("Editor");
if (editorNav is not null)
{
    Invoke(editorNav, "nav Editor");
    var build = ById("BuildButton");
    if (build is not null) Invoke(build, "BuildButton");
    Check(Status("StatusText").Contains("装配"), "editor:build");
}

void Page(string nav, string? id, string? name, string label)
{
    var entry = ByName(nav);
    if (entry is null) { Check(false, "page:" + nav + " nav-missing"); return; }
    Invoke(entry, "nav " + nav);
    var present = id is not null ? ById(id) is not null : ByName(name!) is not null;
    Check(present, label);
}

Page("Search", "QueryBox", null, "page:search");
Page("Commands", "StatusText", null, "page:commands");
Page("Library", "StatusText", null, "page:library");
Page("Orders", "StatusText", null, "page:orders");
Check(ById("NewOrderButton") is not null, "page:orders-new");
var orderTitleBox = ById("NewTitleBox");
var orderNewButton = ById("NewOrderButton");
if (orderTitleBox is not null && orderNewButton is not null)
{
    ((ValuePattern)orderTitleBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue("Smoke 生产单");
    Invoke(orderNewButton, "order New");
    Check(ById("NextActionText") is not null, "page:order-detail");
    Check(ById("RecipeText") is not null, "page:order-detail-recipe");
    Check(ById("LastErrorText") is not null, "page:order-detail-last-error");
}
// V6-03：在 App 数据根准备一张带 provenance 的解释样例单（updated_at=2999 → 列表排最前）。
var dataRoot = Path.Combine(Path.GetDirectoryName(exe) ?? "", "NFStudioData");
var fxScript = Path.Combine(repo, "app", "scripts", "ui_smoke_explain_fixture.py");
try
{
    var fpsi = new ProcessStartInfo("python", "\"" + fxScript + "\" \"" + dataRoot + "\"") { UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true };
    using var fproc = Process.Start(fpsi);
    fproc?.WaitForExit(120000);
    Console.WriteLine("explain-fixture-exit=" + (fproc?.ExitCode ?? -1));
}
catch (Exception ex) { Console.WriteLine("explain-fixture-error=" + ex.Message); }
if (ById("BackButton") is not null)
{
    ById("BackButton")!.SetFocus();
    System.Windows.Forms.SendKeys.SendWait("{ENTER}");
    Thread.Sleep(700);
    Check(ById("OrderList") is not null, "kb:back-to-list");
    var kbList = ById("OrderList");
    var kbItem = kbList?.FindFirst(TreeScope.Descendants,
        new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
    var kbFocused = false;
    try { kbItem?.SetFocus(); kbFocused = kbItem is not null; } catch { }
    Check(kbFocused, "kb:list-item-focus");
    if (kbFocused)
    {
        System.Windows.Forms.SendKeys.SendWait("{ENTER}");
        Thread.Sleep(700);
        Check(ById("NextActionText") is not null, "kb:list-open-detail");
        Check((ById("StatusText")?.Current.Name ?? "").Contains("状态"), "kb:state-readable");
        Check((ById("TitleText")?.Current.Name ?? "").Length > 0, "kb:title-readable");

        // V6-02 干跑：填计划路径 → Tab 到干跑按钮 → Enter 出结果 → Enter 打开槽（全键盘）。
        var dryPlanBox = ById("DryRunPlanPathBox");
        var dryButton = ById("DryRunButton");
        Check(dryPlanBox is not null && dryButton is not null, "page:order-dry-run");
        if (dryPlanBox is not null && dryButton is not null)
        {
            var planPath = Path.Combine(repo, "app", "fixtures", "schema", "valid", "nf-assembly-plan-v2", "minimal.json");
            ((ValuePattern)dryPlanBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue(planPath);
            try { dryPlanBox.SetFocus(); } catch { }
            Thread.Sleep(250);
            System.Windows.Forms.SendKeys.SendWait("{TAB}");
            Thread.Sleep(300);
            var focusId = "";
            try { focusId = AutomationElement.FocusedElement?.Current.AutomationId ?? ""; } catch { }
            Check(focusId == "DryRunButton", "kb:dry-run-tab");
            System.Windows.Forms.SendKeys.SendWait("{ENTER}");
            Thread.Sleep(800);
            Check(Status("DryRunStatusText").Contains("verdict=ready"), "kb:dry-run-enter-result");
            Check(Status("DryRunDigestText").Contains("dry_run_digest"), "dry-run:digest-readable");
            Check(Status("DryRunSummaryText").Contains("summary"), "dry-run:summary-readable");
            Check(ById("DryRunSlotsList") is not null && ById("DryRunStepsList") is not null && ById("DryRunIssuesList") is not null, "dry-run:lists");
            var slotItem = ById("DryRunSlotsList")?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
            Check(slotItem is not null, "dry-run:slot-item");
            if (slotItem is not null)
            {
                try { slotItem.SetFocus(); } catch { }
                System.Windows.Forms.SendKeys.SendWait("{ENTER}");
                Thread.Sleep(400);
                Check(Status("DryRunSlotDetailText").Contains("槽 SLT-01"), "kb:dry-run-open-slot");
            }
        }

        // V6-03 装配解释：加载 coverage → Enter 打开来源卡 → Enter 跳源对象 → 返回（全键盘）。
        var explainBtn = ById("ExplainButton");
        Check(explainBtn is not null, "page:order-explain");
        if (explainBtn is not null)
        {
            try { explainBtn.SetFocus(); } catch { }
            System.Windows.Forms.SendKeys.SendWait("{ENTER}");
            Thread.Sleep(900);
            Console.WriteLine("explain-status=" + Status("ExplainStatusText"));
            Check(Status("ExplainStatusText").Contains("fragments 3"), "kb:explain-load");
            Check(Status("ExplainStatusText").Contains("provenance_digest"), "explain:coverage-readable");
            var fList = ById("ExplainFragmentsList");
            var fItem = fList?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
            Check(fItem is not null, "explain:fragments-list");
            if (fItem is not null)
            {
                try { fItem.SetFocus(); } catch { }
                System.Windows.Forms.SendKeys.SendWait("{ENTER}");
                Thread.Sleep(700);
                Check(Status("ExplainCardText").Contains("来源卡"), "kb:explain-open-card");
                Check(Status("ExplainCardText").Contains("provenance_digest"), "explain:card-digest");
                Check(Status("ExplainCardText").Contains("槽 "), "explain:card-six-fields");
                var lList = ById("ExplainLinksList");
                var lItem = lList?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
                Check(lItem is not null, "explain:links-list");
                if (lItem is not null)
                {
                    try { lItem.SetFocus(); } catch { }
                    System.Windows.Forms.SendKeys.SendWait("{ENTER}");
                    Thread.Sleep(400);
                    Check(Status("ExplainJumpText").Contains("跳到源对象"), "kb:explain-jump-source");
                }
                var explainBack = ById("ExplainBackButton");
                if (explainBack is not null)
                {
                    try { explainBack.SetFocus(); } catch { }
                    System.Windows.Forms.SendKeys.SendWait("{ENTER}");
                    Thread.Sleep(400);
                    Check(Status("ExplainJumpText").Length == 0, "kb:explain-back");
                }
            }
        }
    }
}
Page("Reader", "BodyText", null, "page:reader");
Page("Reader", "BodyText", null, "page:reader-body");
Page("Outline", "StatusText", null, "page:outline");
Page("Blocks", "SummaryText", null, "page:blocks");
Page("Export", "ExportButton", null, "page:export");
Page("Batch", "ManifestBox", null, "page:batch");
Page("Recipes", "RecipeList", null, "page:recipes");
Page("Packs", "PackList", null, "page:packs");
Page("工作台", "WorkspaceTitle", null, "page:workbench");
Page("IADE", null, "Import IADE file", "page:iade");
Page("Merge", "LeftBox", null, "page:merge");
Page("Incremental", "OldBox", null, "page:incremental");
Page("AI", "InstructionBox", null, "page:ai");
Page("Translate", "SourceBox", null, "page:translate");
Page("Agent", "PathBox", null, "page:agent");
Page("CCOS", null, "Build CCOS task", "page:ccos");
Page("Board", "SummaryText", null, "page:board");
Page("Perf", "StatusText", null, "page:perf");
Page("Style", "FontSlider", null, "page:style");
Page("Share", "CopyButton", null, "page:share");
Page("Backup", "StatusText", null, "page:backup");
Page("Settings", "VersionText", null, "page:settings");

process.CloseMainWindow();
Thread.Sleep(500);
if (!process.HasExited) process.Kill();
if (failures.Count > 0)
{
    Console.WriteLine("ui-smoke: FAIL " + string.Join(", ", failures));
    return 3;
}
Console.WriteLine("ui-smoke: ok (" + 26 + " nav, 26 pages)");
return 0;
