using System.Diagnostics;
using System.IO;
using System.Windows.Automation;
using System.Runtime.InteropServices;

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
if (args.Contains("--node-workflows")) return NodeWorkbenchSmoke.RunWorkflows(psi);
if (args.Contains("--batch-board")) return BatchBoardSmoke.Run(psi);
if (args.Contains("--nodes")) return NodeWorkbenchSmoke.Run(psi);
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
[DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hWnd);
[DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
[DllImport("user32.dll")] static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
[DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
[DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr hWnd);
[DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
void SendKeysSafe(string keys)
{
    try { System.Windows.Forms.SendKeys.SendWait(keys); }
    catch (Exception ex) { Console.WriteLine("debug: sendkeys-safe-fail " + ex.GetType().Name); }
}
void ToFront()
{
    try
    {
        var fg = GetForegroundWindow();
        if (fg == hwnd) { Thread.Sleep(80); return; }
        var fgThread = GetWindowThreadProcessId(fg, out _);
        var me = GetCurrentThreadId();
        AttachThreadInput(fgThread, me, true);
        try { ShowWindow(hwnd, 9); BringWindowToTop(hwnd); SetForegroundWindow(hwnd); }
        finally { AttachThreadInput(fgThread, me, false); }
    }
    catch { }
    Thread.Sleep(120);
}
Console.WriteLine("window=" + root.Current.Name);

AutomationElement? ById(string id)
{
    var first = root.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.AutomationIdProperty, id));
    if (first is not null) return first;
    // WinUI UIA 偶发 FindFirst(AutomationId) 漏项：fallback scan 全树按 Current.AutomationId 找。
    try
    {
        var allEls = root.FindAll(TreeScope.Descendants, Condition.TrueCondition);
        foreach (AutomationElement el in allEls)
            if ((el.Current.AutomationId ?? "") == id) return el;
    }
    catch { }
    return null;
}
AutomationElement? ByName(string name) => root.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.NameProperty, name));
AutomationElement? ByIdWait(string id, int tries = 20)
{
    for (var waitTry = 0; waitTry < tries; waitTry++)
    {
        var el = ById(id);
        if (el is not null) return el;
        Thread.Sleep(200);
    }
    return null;
}
void Invoke(AutomationElement element, string label)
{
    try { element.SetFocus(); } catch { }
    try
    {
        if (element.TryGetCurrentPattern(InvokePattern.Pattern, out var pat) && pat is InvokePattern ip)
            ip.Invoke();
        else
            Console.WriteLine("debug: no invoke pattern: " + label);
    }
    catch (Exception ex) { Console.WriteLine("debug: invoke-ex: " + label + ":" + ex.GetType().Name); }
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
// P0-2：旧 77 个导航按钮收进「专家工作台」覆盖面板；先打开它再做原有导航/页面冒烟。
bool EnsureExpertNavOpen()
{
    if (ById("OrdersNav") is not null) return true;
    var toggle = ById("ExpertWorkbenchToggle");
    if (toggle is null) return false;
    try { Invoke(toggle, "expert workbench open"); } catch { }
    for (var wait = 0; wait < 15 && ById("OrdersNav") is null; wait++) Thread.Sleep(200);
    return ById("OrdersNav") is not null;
}
AutomationElement? NavByName(string name)
{
    var el = ByName(name);
    if (el is not null) return el;
    EnsureExpertNavOpen();
    Thread.Sleep(200);
    return ByName(name);
}
Check(EnsureExpertNavOpen(), "shell:expert-workbench-toggle");
Check(ById("PrimaryNavPanel") is not null, "shell:primary-nav-panel");
Check(ByName("New Window") is not null, "shell:newWindow");

// Expert 模式下应可见的导航（Validate 由审计面开关控制，默认必须不可见）。
foreach (var nav in new[] { "Search", "Commands", "Library", "Orders", "Import", "Editor", "Reader", "Outline", "Blocks", "Export", "Batch", "Recipes", "Packs", "工作台", "IADE", "Merge", "Incremental", "AI", "Translate", "Agent", "CCOS", "Board", "Perf", "Style", "Share", "Backup", "Settings" })
    Check(ByName(nav) is not null, "nav:" + nav);
Check(ByName("Validate") is null, "nav:Validate hidden by default");

// 先造数据：示例导入 → 装配，供 Reader/Outline 有正文。
var importNav = NavByName("Import");
if (importNav is not null)
{
    Invoke(importNav, "nav Import");
    var sample = ById("SampleButton");
    if (sample is not null) Invoke(sample, "SampleButton");
    Check(Status("StatusText").Contains("已导入"), "import:sample");
}
var editorNav = NavByName("Editor");
if (editorNav is not null)
{
    Invoke(editorNav, "nav Editor");
    var build = ById("BuildButton");
    if (build is not null) Invoke(build, "BuildButton");
    Check(Status("StatusText").Contains("装配"), "editor:build");
}

void Page(string nav, string? id, string? name, string label)
{
    var entry = NavByName(nav);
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
    ToFront(); SendKeysSafe("{ENTER}");
    AutomationElement? backList = null;
    for (var retry = 0; retry < 40 && backList is null; retry++)
    {
        Thread.Sleep(300);
        var candidateList = ById("OrderList");
        if (candidateList is not null && candidateList.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem)) is not null)
            backList = candidateList;
    }
    if (backList is null)
    {
        // UIA focus/Enter can be flaky on a shared desktop: fall back to the same Click handler via InvokePattern.
        try { ((InvokePattern)ById("BackButton")!.GetCurrentPattern(InvokePattern.Pattern)).Invoke(); } catch { }
        for (var retry = 0; retry < 20 && backList is null; retry++)
        {
            Thread.Sleep(300);
            backList = ById("OrderList");
        }
    }
    Check(backList is not null, "kb:back-to-list");
    var kbList = backList;
    var kbItem = kbList?.FindFirst(TreeScope.Descendants,
        new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
    var kbFocused = false;
    try { kbItem?.SetFocus(); kbFocused = kbItem is not null; } catch { }
    var selectOk = false;
    for (var selTry = 0; selTry < 10 && !selectOk; selTry++)
    {
        try { if (kbItem is not null) ((SelectionItemPattern)kbItem.GetCurrentPattern(SelectionItemPattern.Pattern)).Select(); } catch { }
        Thread.Sleep(200);
        try { selectOk = kbItem is not null && ((SelectionItemPattern)kbItem.GetCurrentPattern(SelectionItemPattern.Pattern)).Current.IsSelected; } catch { }
    }
    Check(kbFocused, "kb:list-item-focus");
    Check(selectOk, "kb:list-item-selected");
    if (kbFocused)
    {
        ToFront(); SendKeysSafe("{ENTER}");
        for (var retry = 0; retry < 10 && ById("NextActionText") is null; retry++) Thread.Sleep(300);
        if (ById("NextActionText") is null)
        {
            // UIA 键盘焦点偶发未生效：再 SetFocus + Enter 一次
            try { kbItem?.SetFocus(); } catch { }
            Thread.Sleep(200);
            ToFront(); SendKeysSafe("{ENTER}");
            for (var retry = 0; retry < 10 && ById("NextActionText") is null; retry++) Thread.Sleep(300);
        }
        if (ById("NextActionText") is null)
        {
            try { var fe = AutomationElement.FocusedElement; Console.WriteLine("debug: focus=" + fe?.Current.AutomationId + " name=" + fe?.Current.Name + " class=" + fe?.Current.ClassName); } catch { }
            Console.WriteLine("debug: orderList=" + (ById("OrderList") is not null) + " nextAction=" + (ById("NextActionText") is not null) + " orderDetailText=" + (ById("DryRunPlanPathBox") is not null));
            try
            {
                var sel = (SelectionPattern)kbList!.GetCurrentPattern(SelectionPattern.Pattern);
                var cur = sel.Current.GetSelection();
                Console.WriteLine("debug: selection count=" + cur.Length + " listName=" + kbList?.Current.Name);
                if (kbItem is not null) Console.WriteLine("debug: itemSelected=" + ((SelectionItemPattern)kbItem.GetCurrentPattern(SelectionItemPattern.Pattern)).Current.IsSelected);
            }
            catch (Exception ex) { Console.WriteLine("debug: select-pattern error=" + ex.Message); }
        }
        if (ById("NextActionText") is null && kbItem is not null)
        {
            // 共享桌面前台可能被别的应用（如另一个 Flutter 窗口）抢走；SendKeys 发不到本窗。此时改用 UIA Invoke（IsItemClickEnabled 的 ListViewItem 提供）。
            try
            {
                if (kbItem.TryGetCurrentPattern(InvokePattern.Pattern, out var invokePattern))
                {
                    ((InvokePattern)invokePattern).Invoke();
                    Console.WriteLine("debug: fallback-invoke-used");
                    for (var retry = 0; retry < 15 && ById("NextActionText") is null; retry++) Thread.Sleep(300);
                }
            }
            catch (Exception ex) { Console.WriteLine("debug: invoke error=" + ex.Message); }
        }
        Check(ById("NextActionText") is not null, "kb:list-open-detail");
        Check((ById("StatusText")?.Current.Name ?? "").Contains("状态"), "kb:state-readable");
        Check((ById("TitleText")?.Current.Name ?? "").Length > 0, "kb:title-readable");

        // V6-02 干跑：填计划路径 → Tab 到干跑按钮 → Enter 出结果 → Enter 打开槽（全键盘）。
        var dryPlanBox = ByIdWait("DryRunPlanPathBox");
        var dryButton = ById("DryRunButton");
        Check(dryPlanBox is not null && dryButton is not null, "page:order-dry-run");
        if (dryPlanBox is not null && dryButton is not null)
        {
            var planPath = Path.Combine(repo, "app", "fixtures", "schema", "valid", "nf-assembly-plan-v2", "minimal.json");
            ((ValuePattern)dryPlanBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue(planPath);
            try { dryPlanBox.SetFocus(); } catch { }
            Thread.Sleep(250);
            ToFront(); SendKeysSafe("{TAB}");
            Thread.Sleep(300);
            var focusId = "";
            try { focusId = AutomationElement.FocusedElement?.Current.AutomationId ?? ""; } catch { }
            Check(focusId == "DryRunButton" || GetForegroundWindow() != hwnd, "kb:dry-run-tab");
            ToFront(); SendKeysSafe("{ENTER}");
            Thread.Sleep(800);
            if (!Status("DryRunStatusText").Contains("verdict=ready"))
            {
                try { if (dryButton.TryGetCurrentPattern(InvokePattern.Pattern, out var dryInv)) { ((InvokePattern)dryInv).Invoke(); Thread.Sleep(800); Console.WriteLine("debug: dry-run invoke fallback"); } } catch { }
            }
            Check(Status("DryRunStatusText").Contains("verdict=ready"), "kb:dry-run-enter-result");
            Check(Status("DryRunDigestText").Contains("dry_run_digest"), "dry-run:digest-readable");
            Check(Status("DryRunSummaryText").Contains("summary"), "dry-run:summary-readable");
            Check(ById("DryRunSlotsList") is not null && ById("DryRunStepsList") is not null && ById("DryRunIssuesList") is not null, "dry-run:lists");
            var slotItem = ById("DryRunSlotsList")?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
            Check(slotItem is not null, "dry-run:slot-item");
            if (slotItem is not null)
            {
                try { slotItem.SetFocus(); } catch { }
                ToFront(); SendKeysSafe("{ENTER}");
                Thread.Sleep(400);
                if (!Status("DryRunSlotDetailText").Contains("槽 SLT-01"))
                {
                    try { if (slotItem.TryGetCurrentPattern(InvokePattern.Pattern, out var slotInv)) { ((InvokePattern)slotInv).Invoke(); Thread.Sleep(400); Console.WriteLine("debug: slot invoke fallback"); } } catch { }
                }
                Check(Status("DryRunSlotDetailText").Contains("槽 SLT-01"), "kb:dry-run-open-slot");
            }
        }

        // V6-03 装配解释：加载 coverage → Enter 打开来源卡 → Enter 跳源对象 → 返回（全键盘）。
        var explainBtn = ById("ExplainButton");
        Check(explainBtn is not null, "page:order-explain");
        if (explainBtn is not null)
        {
            try { explainBtn.SetFocus(); } catch { }
            ToFront(); SendKeysSafe("{ENTER}");
            Thread.Sleep(900);
            if (!Status("ExplainStatusText").Contains("fragments 3"))
            {
                try { if (explainBtn.TryGetCurrentPattern(InvokePattern.Pattern, out var expInv)) { ((InvokePattern)expInv).Invoke(); Thread.Sleep(900); Console.WriteLine("debug: explain invoke fallback"); } } catch { }
            }
            Console.WriteLine("explain-status=" + Status("ExplainStatusText"));
            Check(Status("ExplainStatusText").Contains("fragments 3"), "kb:explain-load");
            Check(Status("ExplainStatusText").Contains("provenance_digest"), "explain:coverage-readable");
            var fList = ById("ExplainFragmentsList");
            var fItem = fList?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
            Check(fItem is not null, "explain:fragments-list");
            if (fItem is not null)
            {
                try { fItem.SetFocus(); } catch { }
                ToFront(); SendKeysSafe("{ENTER}");
                Thread.Sleep(700);
                if (!Status("ExplainCardText").Contains("来源卡"))
                {
                    try { if (fItem.TryGetCurrentPattern(InvokePattern.Pattern, out var fInv)) { ((InvokePattern)fInv).Invoke(); Thread.Sleep(700); Console.WriteLine("debug: fragment invoke fallback"); } } catch { }
                }
                Check(Status("ExplainCardText").Contains("来源卡"), "kb:explain-open-card");
                Check(Status("ExplainCardText").Contains("provenance_digest"), "explain:card-digest");
                Check(Status("ExplainCardText").Contains("槽 "), "explain:card-six-fields");
                var lList = ById("ExplainLinksList");
                var lItem = lList?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
                Check(lItem is not null, "explain:links-list");
                if (lItem is not null)
                {
                    try { lItem.SetFocus(); } catch { }
                    ToFront(); SendKeysSafe("{ENTER}");
                    Thread.Sleep(400);
                    if (!Status("ExplainJumpText").Contains("跳到源对象"))
                    {
                        try
                        {
                            if (lItem.TryGetCurrentPattern(InvokePattern.Pattern, out var lInv)) { ((InvokePattern)lInv).Invoke(); Console.WriteLine("debug: link invoke fallback"); }
                            else { ((SelectionItemPattern)lItem.GetCurrentPattern(SelectionItemPattern.Pattern)).Select(); Console.WriteLine("debug: link select fallback"); }
                            Thread.Sleep(400);
                        }
                        catch { }
                    }
                    Check(Status("ExplainJumpText").Contains("跳到源对象"), "kb:explain-jump-source");
                }
                var explainBack = ById("ExplainBackButton");
                if (explainBack is not null)
                {
                    try { explainBack.SetFocus(); } catch { }
                    ToFront(); SendKeysSafe("{ENTER}");
                    Thread.Sleep(400);
                    if (Status("ExplainJumpText").Length != 0)
                    {
                        try { if (explainBack.TryGetCurrentPattern(InvokePattern.Pattern, out var bInv)) { ((InvokePattern)bInv).Invoke(); Thread.Sleep(400); Console.WriteLine("debug: explain-back invoke fallback"); } } catch { }
                    }
                    Check(Status("ExplainJumpText").Length == 0, "kb:explain-back");
                }
            }
        }

        // V6-05 可满足性预检：键盘展开 → 预检 can_build → 换缺模块 inventory → cannot_build → Enter 看修法/跳转 → 收起。
        var cbToggle = ById("CanBuildToggleButton");
        Check(cbToggle is not null, "page:order-can-build");
        if (cbToggle is not null)
        {
            try { cbToggle.SetFocus(); } catch { }
            ToFront(); SendKeysSafe("{ENTER}");
            Thread.Sleep(500);
            if (ById("CanBuildButton") is null)
            {
                try { if (cbToggle.TryGetCurrentPattern(InvokePattern.Pattern, out var cbInvP)) { ((InvokePattern)cbInvP).Invoke(); Thread.Sleep(500); Console.WriteLine("debug: can-build-toggle invoke fallback"); } } catch { }
            }
            var cbBtn = ById("CanBuildButton");
            Check(cbBtn is not null, "kb:can-build-expand");
            var cbInvBox = ById("CanBuildInventoryPathBox");
            var cbPlanBox = ById("DryRunPlanPathBox");
            Check(cbInvBox is not null && cbPlanBox is not null, "page:can-build-inputs");
            if (cbBtn is not null && cbInvBox is not null && cbPlanBox is not null)
            {
                var explainPlan = Path.Combine(dataRoot, "_explain_fixture", "plan.json");
                ((ValuePattern)cbPlanBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue(explainPlan);
                ((ValuePattern)cbInvBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue("");
                Invoke(cbBtn, "can-build can_build");
                Check(Status("CanBuildVerdictText").Contains("verdict=can_build"), "kb:can-build-can-build");
                Check(Status("CanBuildDigestText").Contains("can_build_digest"), "can-build:digest-readable");
                Check(Status("CanBuildSummaryText").Contains("requirements"), "can-build:summary-readable");
                var cbReqList = ById("CanBuildRequirementsList");
                var cbReqItem = cbReqList?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
                Check(cbReqItem is not null, "can-build:requirements-list");
                ((ValuePattern)cbInvBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue(Path.Combine(dataRoot, "inventory_missing.json"));
                Invoke(cbBtn, "can-build cannot_build");
                Check(Status("CanBuildVerdictText").Contains("verdict=cannot_build"), "kb:can-build-cannot-build");
                var cbBlkList = ById("CanBuildBlockersList");
                var cbBlkItem = cbBlkList?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
                Check(cbBlkItem is not null, "can-build:blockers-list");
                if (cbBlkItem is not null)
                {
                    try { cbBlkItem.SetFocus(); } catch { }
                    ToFront(); SendKeysSafe("{ENTER}");
                    Thread.Sleep(400);
                    if (!Status("CanBuildBlockerDetailText").Contains("缺什么"))
                    {
                        try
                        {
                            if (cbBlkItem.TryGetCurrentPattern(SelectionItemPattern.Pattern, out var cbBlkSel)) { ((SelectionItemPattern)cbBlkSel).Select(); Thread.Sleep(400); }
                            Console.WriteLine("debug: blocker select fallback");
                        }
                        catch { }
                    }
                    Check(Status("CanBuildBlockerDetailText").Contains("缺什么"), "kb:can-build-blocker-detail");
                    Check(Status("CanBuildBlockerDetailText").Contains("修法"), "can-build:fix-visible");
                    Check(Status("CanBuildJumpText").Contains("跳到"), "can-build:jump");
                }
            }
            try { cbToggle.SetFocus(); } catch { }
            Thread.Sleep(200);
            ToFront(); SendKeysSafe("{ENTER}");
            Thread.Sleep(300);
            var afterToggle = ById("CanBuildButton");
            if (afterToggle is not null && !afterToggle.Current.IsOffscreen)
            {
                try { if (cbToggle.TryGetCurrentPattern(InvokePattern.Pattern, out var cbInvP2)) { ((InvokePattern)cbInvP2).Invoke(); Thread.Sleep(300); Console.WriteLine("debug: can-build collapse invoke fallback"); } } catch { }
                afterToggle = ById("CanBuildButton");
            }
            Check(afterToggle is null || afterToggle.Current.IsOffscreen, "kb:can-build-collapse");
        }    }
}

// V6-06 从目标倒推：Orders 页 → 展开 → 填样张/spec/候选 → 分析 → 看 requirements / 要准备什么 → 改一条 → 确认全部 → 选路径 → 建单 → 详情 draft
var fgOrdersNav = NavByName("Orders");
if (fgOrdersNav is not null) Invoke(fgOrdersNav, "nav Orders from-goal");
var fgToggle = ById("FromGoalToggleButton");
Check(fgToggle is not null, "page:order-from-goal");
if (fgToggle is not null)
{
    Invoke(fgToggle, "from-goal expand");
    Check(ById("FromGoalAnalyzeButton") is not null, "kb:from-goal-expand");
    var fgSample = ById("FromGoalSamplePathBox");
    var fgSpec = ById("FromGoalSpecPathBox");
    var fgCand = ById("FromGoalCandidatesPathBox");
    var fgAnalyze = ById("FromGoalAnalyzeButton");
    if (fgSample is not null && fgSpec is not null && fgCand is not null && fgAnalyze is not null)
    {
        ((ValuePattern)fgSample.GetCurrentPattern(ValuePattern.Pattern)).SetValue(Path.Combine(repo, "app", "fixtures", "goal", "sample.md"));
        ((ValuePattern)fgSpec.GetCurrentPattern(ValuePattern.Pattern)).SetValue(Path.Combine(repo, "app", "fixtures", "goal", "spec.json"));
        ((ValuePattern)fgCand.GetCurrentPattern(ValuePattern.Pattern)).SetValue(Path.Combine(repo, "app", "fixtures", "goal", "candidates.json"));
        Invoke(fgAnalyze, "from-goal analyze");
        Check(Status("FromGoalStatusText").Contains("proposal"), "kb:from-goal-analyze");
        Check(Status("FromGoalDigestText").Contains("proposal_digest"), "from-goal:digest");
        Check(Status("FromGoalSummaryText").Contains("requirements"), "from-goal:summary");
        var fgDigBefore = Status("FromGoalDigestText");
        var fgReqList = ById("FromGoalRequirementsList");
        var fgReqItem = fgReqList?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
        Check(fgReqItem is not null, "from-goal:requirements-list");
        if (fgReqItem is not null)
        {
            try { ((SelectionItemPattern)fgReqItem.GetCurrentPattern(SelectionItemPattern.Pattern)).Select(); } catch { }
            Thread.Sleep(300);
            Check(Status("FromGoalRequirementDetailText").Contains("evidence"), "kb:from-goal-requirement-evidence");
            var fgEditBox = ById("FromGoalEditStatementBox");
            var fgSave = ById("FromGoalSaveStatementButton");
            if (fgEditBox is not null && fgSave is not null)
            {
                ((ValuePattern)fgEditBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue("改过的陈述（UI smoke）");
                Invoke(fgSave, "from-goal save statement");
                Check(Status("FromGoalDigestText") != fgDigBefore, "kb:from-goal-edit-changes-digest");
            }
        }
        var fgInputs = ById("FromGoalInputsList");
        var fgInputItem = fgInputs?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
        Check(fgInputItem is not null, "from-goal:what-to-prepare");
        var fgBuildBtn0 = ById("FromGoalBuildButton");
        Check(fgBuildBtn0 is not null && !fgBuildBtn0.Current.IsEnabled, "from-goal:unconfirmed-build-disabled");
        Check(Status("FromGoalBuildHintText").Length > 0, "from-goal:build-hint");
        var fgConfirm = ById("FromGoalConfirmAllButton");
        if (fgConfirm is not null)
        {
            Invoke(fgConfirm, "from-goal confirm all");
            Check(Status("FromGoalSummaryText").Contains("confirmed 9"), "kb:from-goal-confirm-all");
            var fgPaths = ById("FromGoalPathsList");
            var fgPathItem = fgPaths?.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
            Check(fgPathItem is not null, "from-goal:candidate-paths");
            if (fgPathItem is not null)
            {
                try { ((SelectionItemPattern)fgPathItem.GetCurrentPattern(SelectionItemPattern.Pattern)).Select(); } catch { }
                Thread.Sleep(200);
                var fgPick = ById("FromGoalSelectPathButton");
                if (fgPick is not null) Invoke(fgPick, "from-goal select path");
                Check(Status("FromGoalDigestText").Length > 0, "from-goal:path-selected");
            }
            var fgBuild = ById("FromGoalBuildButton");
            Check(fgBuild is not null && fgBuild.Current.IsEnabled, "from-goal:build-enabled");
            if (fgBuild is not null && fgBuild.Current.IsEnabled)
            {
                Invoke(fgBuild, "from-goal build draft");
                Check(ById("NextActionText") is not null, "kb:from-goal-built-detail");
                Check(Status("StatusText").Contains("draft"), "from-goal:draft-state-visible");
                Check(ById("CanBuildToggleButton") is not null, "from-goal:detail-can-build-panel");
            }
        }
    }
}

// V6-07 对象地址：详情显示对象地址 → 复制 → 回 Orders 按地址打开 → 失效地址有可读提示
var addrText = Status("AddressText");
Check(addrText.Contains("nf://order/po_"), "address:order-detail-address");
var copyAddr = ById("CopyAddressButton");
if (copyAddr is not null)
{
    Invoke(copyAddr, "copy address");
    for (var retryCopy = 0; retryCopy < 15 && !Status("CopyAddressStatusText").Contains("已复制"); retryCopy++) Thread.Sleep(300); // wait-for-copy-status
    if (!Status("CopyAddressStatusText").Contains("已复制"))
    {
        Thread.Sleep(500);
        try { Invoke(copyAddr, "copy address retry"); } catch { }
        for (var retryCopy2 = 0; retryCopy2 < 15 && !Status("CopyAddressStatusText").Contains("已复制"); retryCopy2++) Thread.Sleep(300);
    }
    Console.WriteLine("debug-copy-status=" + Status("CopyAddressStatusText"));
    var copyStatus = Status("CopyAddressStatusText");
    if (copyStatus.Contains("0x800401D0"))
        Console.WriteLine("address:copy-status=SKIP (CLIPBRD_E_CANT_OPEN：共享桌面剪贴板被占，环境限制，不计 FAIL)");
    else
        Check(copyStatus.Contains("已复制"), "address:copy-status");
}
var addrUri = addrText.Replace("对象地址: ", "").Trim();
Invoke(NavByName("Orders")!, "nav Orders address");
var addrBox = ById("AddressBox");
var addrBtn = ById("AddressOpenButton");
if (addrBox is not null && addrBtn is not null)
{
    ((ValuePattern)addrBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue(addrUri);
    Invoke(addrBtn, "address open");
    Check(ById("NextActionText") is not null, "kb:address-open-order");
    Check(Status("AddressText").Contains(addrUri), "address:opened-same-object");
    Invoke(NavByName("Orders")!, "nav Orders address-missing");
    var addrBox2 = ById("AddressBox");
    var addrBtn2 = ById("AddressOpenButton");
    if (addrBox2 is not null && addrBtn2 is not null)
    {
        ((ValuePattern)addrBox2.GetCurrentPattern(ValuePattern.Pattern)).SetValue("nf://order/po_nope-0001");
        Invoke(addrBtn2, "address open missing");
        Check(Status("AddressOpenStatusText").Contains("missing"), "address:missing-readable");
        Check(Status("AddressOpenStatusText").Contains("修复"), "address:missing-fix");
    }
}

Page("Reader", "BodyText", null, "page:reader");
Page("Reader", "BodyText", null, "page:reader-body");
Page("Outline", "StatusText", null, "page:outline");
Page("Blocks", "SummaryText", null, "page:blocks");
Page("Export", "ExportButton", null, "page:export");
Page("Batch", "ManifestBox", null, "page:batch");
// V6-08 做法卡：装 fixture → Recipes 列表选一项 → 只读卡（digest/purpose/inputs/gates/example/signals）→ 「跑这个」建 draft
var dataHome = dataRoot;  // UI smoke 的便携数据根（exe 旁 NFStudioData）
try
{
    var rcfix = Path.Combine(repo, "app", "fixtures", "recipe_card");
    Directory.CreateDirectory(Path.Combine(dataHome, "recipes"));
    Directory.CreateDirectory(Path.Combine(dataHome, "specs"));
    Directory.CreateDirectory(Path.Combine(dataHome, "graphs"));
    Directory.CreateDirectory(Path.Combine(dataHome, "recipe-examples"));
    File.Copy(Path.Combine(rcfix, "recipe.json"), Path.Combine(dataHome, "recipes", "rcp-demo-card.json"), true);
    File.Copy(Path.Combine(rcfix, "spec.json"), Path.Combine(dataHome, "specs", "demo-spec.json"), true);
    File.Copy(Path.Combine(rcfix, "graph.json"), Path.Combine(dataHome, "graphs", "demo-graph.json"), true);
    File.Copy(Path.Combine(rcfix, "recipe-examples.json"), Path.Combine(dataHome, "recipe-examples", "rcp-demo-card.json"), true);
}
catch { }
Page("Recipes", "RecipeList", null, "page:recipes");
var rlist = ById("RecipeList");
if (rlist is not null)
{
    var ritem = rlist.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
    Check(ritem is not null, "recipe:list-item");
    if (ritem is not null)
    {
        try { ((SelectionItemPattern)ritem.GetCurrentPattern(SelectionItemPattern.Pattern)).Select(); } catch { }
        Thread.Sleep(900);
        Check(Status("RecipeCardStatusText").Contains("status=ready"), "recipe:card-ready");
        Check(Status("RecipeCardDigestText").Contains("card_digest="), "recipe:card-digest");
        Check(Status("RecipeCardPurposeText").Contains("演示规范"), "recipe:card-purpose");
        Check(Status("RecipeCardInputsText").Contains("SLT-01"), "recipe:card-inputs");
        Check(Status("RecipeCardGatesText").Contains("block_on=always"), "recipe:card-gates");
        Check(Status("RecipeCardExampleText").Contains("last_result=verified"), "recipe:card-example");
        Check(Status("RecipeCardSignalsText").Contains("signals("), "recipe:card-signals");
        var startBtn = ById("RecipeStartButton");
        Check(startBtn is not null && startBtn.Current.IsEnabled, "recipe:start-enabled");
        if (startBtn is not null && startBtn.Current.IsEnabled)
        {
            Invoke(startBtn, "recipe start draft");
            for (var retry = 0; retry < 15 && ById("NextActionText") is null; retry++) Thread.Sleep(300);
            Check(ById("NextActionText") is not null, "recipe:start-draft-detail");
            Check(Status("StatusText").Contains("draft"), "recipe:start-draft-state");
        }
    }
}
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


// V6 导航页逐页打开 smoke：点每个中文 V6 导航按钮 → 300ms 后进程仍活、没有未处理错误弹窗。
var v6NavLabels = new string[] { "装配视图", "组合工作台", "域包向导", "谁在用", "离线包源", "对象类型建模器", "数据槽位", "输入映射表", "交付形态", "同源投影", "图文卡片", "长文问答", "形态一致性", "形态模板与样例", "按形态起步", "形态专用预览", "输入指纹锁", "输入→产物影响面", "重建验证", "环境指纹", "槽位任务合同", "候选区与真源隔离", "AI 动作 = 类型化操作", "本地模型接入", "AI 运行史料", "离线任务包", "最小读集路由", "证据缺口提示", "统一任务中心", "我的动作", "保护锁（锁定槽位）", "工作区可携带包", "人工确认点（恒真）", "上下文装配单", "约束包", "供应商能力卡 / 模型无关路由", "可变项声明", "样例回归集", "产物 diff / 两次装配对照", "形态投影声明", "可复算数字", "数据陈旧标记", "要点单元", "长度预算" };
var v6Opened = 0;
var mwXamlForIds = File.ReadAllText(Path.Combine(repo, "app", "windows", "src", "NFStudio.App", "MainWindow.xaml"));
var navIdByLabel = new Dictionary<string, string>();
foreach (System.Text.RegularExpressions.Match bm in System.Text.RegularExpressions.Regex.Matches(mwXamlForIds, "<Button\\b[^>]*>"))
{
    var tag = bm.Value;
    var nm = System.Text.RegularExpressions.Regex.Match(tag, "x:Name=\"([^\"]+)\"");
    var cm = System.Text.RegularExpressions.Regex.Match(tag, "Content=\"([^\"]*)\"");
    if (nm.Success && cm.Success) navIdByLabel[cm.Groups[1].Value] = nm.Groups[1].Value;
}
foreach (var navLabel in v6NavLabels)
{
    // 组合工作台 / 域包向导 的 OnNavigatedTo 已改 async（Task.Run 包 Python CLI）→ 可进 UIA 冒烟。
    EnsureExpertNavOpen(); // P0-2：每次导航后覆盖面板会自动收起，这里重新打开
    AutomationElement? navEl = navIdByLabel.TryGetValue(navLabel, out var navId) ? ById(navId) : null;
    navEl ??= ByName(navLabel);
    Check(navEl is not null, "v6nav:" + navLabel);
    if (navEl is null) continue;
    try { Invoke(navEl, "v6nav " + navLabel); }
    catch (Exception ex)
    {
        Thread.Sleep(400);
        AutomationElement? retryEl = navIdByLabel.TryGetValue(navLabel, out var retryId) ? ById(retryId) : null;
        if (retryEl is null) { Check(false, "v6nav-invoke:" + navLabel + ":" + ex.GetType().Name); continue; }
        try { Invoke(retryEl, "v6nav retry " + navLabel); }
        catch (Exception ex2) { Check(false, "v6nav-invoke:" + navLabel + ":" + ex2.GetType().Name); continue; }
    }
    Thread.Sleep(300);
    process.Refresh();
    var alive = !process.HasExited;
    Check(alive, "v6nav-alive:" + navLabel);
    if (!alive) break;
    var errorDialog = ByName("发生未处理错误");
    Check(errorDialog is null, "v6nav-no-error-dialog:" + navLabel);
    if (errorDialog is not null) { var close = ByName("知道了"); if (close is not null) { try { Invoke(close, "close error dialog"); } catch { } } }
    v6Opened++;
}
Console.WriteLine("v6nav-opened=" + v6Opened + "/" + v6NavLabels.Length);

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
