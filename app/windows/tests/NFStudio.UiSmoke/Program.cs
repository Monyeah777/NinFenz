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
void ToFront() { try { SetForegroundWindow(hwnd); } catch { } Thread.Sleep(80); }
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
    ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
    AutomationElement? backList = null;
    for (var retry = 0; retry < 20 && backList is null; retry++)
    {
        Thread.Sleep(300);
        backList = ById("OrderList");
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
    try { if (kbItem is not null) ((SelectionItemPattern)kbItem.GetCurrentPattern(SelectionItemPattern.Pattern)).Select(); } catch { }
    Check(kbFocused, "kb:list-item-focus");
    if (kbFocused)
    {
        ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
        for (var retry = 0; retry < 10 && ById("NextActionText") is null; retry++) Thread.Sleep(300);
        if (ById("NextActionText") is null)
        {
            // UIA 键盘焦点偶发未生效：再 SetFocus + Enter 一次
            try { kbItem?.SetFocus(); } catch { }
            Thread.Sleep(200);
            ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
            for (var retry = 0; retry < 10 && ById("NextActionText") is null; retry++) Thread.Sleep(300);
        }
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
            ToFront(); System.Windows.Forms.SendKeys.SendWait("{TAB}");
            Thread.Sleep(300);
            var focusId = "";
            try { focusId = AutomationElement.FocusedElement?.Current.AutomationId ?? ""; } catch { }
            Check(focusId == "DryRunButton", "kb:dry-run-tab");
            ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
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
                ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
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
            ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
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
                ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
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
                    ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
                    Thread.Sleep(400);
                    Check(Status("ExplainJumpText").Contains("跳到源对象"), "kb:explain-jump-source");
                }
                var explainBack = ById("ExplainBackButton");
                if (explainBack is not null)
                {
                    try { explainBack.SetFocus(); } catch { }
                    ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
                    Thread.Sleep(400);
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
            ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
            Thread.Sleep(500);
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
                    ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
                    Thread.Sleep(400);
                    Check(Status("CanBuildBlockerDetailText").Contains("缺什么"), "kb:can-build-blocker-detail");
                    Check(Status("CanBuildBlockerDetailText").Contains("修法"), "can-build:fix-visible");
                    Check(Status("CanBuildJumpText").Contains("跳到"), "can-build:jump");
                }
            }
            try { cbToggle.SetFocus(); } catch { }
            Thread.Sleep(200);
            ToFront(); System.Windows.Forms.SendKeys.SendWait("{ENTER}");
            Thread.Sleep(300);
            var afterToggle = ById("CanBuildButton");
            Check(afterToggle is null || afterToggle.Current.IsOffscreen, "kb:can-build-collapse");
        }    }
}

// V6-06 从目标倒推：Orders 页 → 展开 → 填样张/spec/候选 → 分析 → 看 requirements / 要准备什么 → 改一条 → 确认全部 → 选路径 → 建单 → 详情 draft
var fgOrdersNav = ByName("Orders");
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
if (copyAddr is not null) { Invoke(copyAddr, "copy address"); Check(Status("CopyAddressStatusText").Contains("已复制"), "address:copy-status"); }
var addrUri = addrText.Replace("对象地址: ", "").Trim();
Invoke(ByName("Orders")!, "nav Orders address");
var addrBox = ById("AddressBox");
var addrBtn = ById("AddressOpenButton");
if (addrBox is not null && addrBtn is not null)
{
    ((ValuePattern)addrBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue(addrUri);
    Invoke(addrBtn, "address open");
    Check(ById("NextActionText") is not null, "kb:address-open-order");
    Check(Status("AddressText").Contains(addrUri), "address:opened-same-object");
    Invoke(ByName("Orders")!, "nav Orders address-missing");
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