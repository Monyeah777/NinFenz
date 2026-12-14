using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Automation;
using System.Windows.Forms;

// 0.4.0-preview.2 原生 IADE 剩余交互点验：
//   1) 文件/文件夹选择器  2) 修复工作区  3) 搜索“下一页”
// 只通过 UI Automation 驱动（不直接改 app 数据），把每一步的状态文本与磁盘结果打出来。
// 法：WinUI 3 应用内嵌的 IFileDialog 是主窗口树里的 #32770 子窗口（不是独立的顶层窗口），
//     所以按“主窗口内找 #32770 + 文件名编辑框 + 回车确认”的路径驱动。

// DPI：进程必须按物理像素工作，否则 GetWindowRect/UIA 坐标在缩放屏上会偏，鼠标点击打空。
Native.SetProcessDpiAwarenessContext(new IntPtr(-4));

var log = new StringBuilder();
void Log(string line)
{
    Console.WriteLine(line);
    log.AppendLine(line);
}

var repo = Path.GetFullPath(AppContext.BaseDirectory);
for (var i = 0; i < 8 && !File.Exists(Path.Combine(repo, "AGENTS.md")); i++)
    repo = Path.GetFullPath(Path.Combine(repo, ".."));
var workDir = Path.Combine(repo, ".nf-logs", "iade-smoke");
Directory.CreateDirectory(workDir);
var assetOut = Path.Combine(workDir, "asset-out");
Directory.CreateDirectory(assetOut);
var manyBlocks = Path.Combine(workDir, "many-blocks.md");
{
    var sb = new StringBuilder();
    sb.AppendLine("# 分页样本");
    sb.AppendLine();
    for (var i = 1; i <= 60; i++)
    {
        sb.AppendLine($"NEEDLE paragraph {i}: 这是第 {i} 段用于验证搜索分页的正文。");
        sb.AppendLine();
    }
    File.WriteAllText(manyBlocks, sb.ToString(), new UTF8Encoding(false));
}
Log("repo=" + repo);
Log("manyBlocks=" + manyBlocks + " (" + new FileInfo(manyBlocks).Length + " bytes)");

var exe = Environment.GetEnvironmentVariable("NF_IADE_EXE")
    ?? Path.Combine(repo, "app", "windows", "src", "NFStudio.App", "bin", "x64", "Release", "net8.0-windows10.0.19041.0", "NFStudio.App.exe");
var dll = Environment.GetEnvironmentVariable("NF_CORE_DLL")
    ?? Path.Combine(repo, "app", "core", "target", "release", "nf_app_core.dll");
if (!File.Exists(exe)) { Log("missing exe: " + exe); return 1; }
if (!File.Exists(dll)) { Log("missing core dll: " + dll); return 1; }

var psi = new ProcessStartInfo(exe) { UseShellExecute = false };
psi.Environment["NF_CORE_DLL"] = dll;
using var process = Process.Start(psi) ?? throw new InvalidOperationException("start failed");
IntPtr hwnd = IntPtr.Zero;
for (var i = 0; i < 40 && hwnd == IntPtr.Zero; i++)
{
    Thread.Sleep(500);
    process.Refresh();
    hwnd = process.MainWindowHandle;
}
Log("hwnd=" + hwnd);
if (hwnd == IntPtr.Zero) { process.Kill(); return 2; }
var root = AutomationElement.FromHandle(hwnd);
Log("window=" + root.Current.Name);
Log($"main visible={Native.IsWindowVisible(hwnd)} iconic={Native.IsIconic(hwnd)} rect={Native.RectOf(hwnd)}");
Native.ShowWindow(hwnd, 9 /* SW_RESTORE */);
var focusOk = Native.ForceForeground(hwnd);
Log("forceForeground=" + focusOk);
if (!focusOk)
{
    for (var i = 0; i < 8 && !focusOk; i++)
    {
        Native.AltTab();
        Thread.Sleep(500);
        focusOk = Native.GetForegroundWindow() == hwnd;
        Log($"altTab[{i}] fg={Native.ForegroundProcess()} match={focusOk}");
    }
}
Log($"after restore visible={Native.IsWindowVisible(hwnd)} iconic={Native.IsIconic(hwnd)} rect={Native.RectOf(hwnd)} fg={Native.ForegroundProcess()}");
var dumpMode = args.Contains("dump");

AutomationElement? ById(string id) =>
    root.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.AutomationIdProperty, id));
AutomationElement? ByButton(string name) =>
    root.FindFirst(TreeScope.Descendants, new AndCondition(
        new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button),
        new PropertyCondition(AutomationElement.NameProperty, name)));

AutomationElement? WaitFor(Func<AutomationElement?> probe, string label, int timeoutMs = 10000)
{
    var end = Environment.TickCount + timeoutMs;
    while (Environment.TickCount < end)
    {
        var found = probe();
        if (found is not null) return found;
        Thread.Sleep(200);
    }
    Log("timeout waiting: " + label);
    return null;
}

void Invoke(AutomationElement? element, string label, int settleMs = 900)
{
    if (element is null) throw new InvalidOperationException(label + " missing");
    try { element.SetFocus(); } catch { }
    ((InvokePattern)element.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
    Thread.Sleep(settleMs);
}

string Status() => ById("StatusText")?.Current.Name ?? "<none>";

void SetText(string id, string value)
{
    var box = ById(id) ?? throw new InvalidOperationException(id + " missing");
    ((ValuePattern)box.GetCurrentPattern(ValuePattern.Pattern)).SetValue(value);
    Thread.Sleep(400);
}

int ListCount(string id)
{
    var list = ById(id);
    if (list is null) return -1;
    return list.FindAll(TreeScope.Children, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem)).Count;
}

void ClickAt(int x, int y)
{
    Native.SetCursorPos(x, y);
    Thread.Sleep(120);
    Native.mouse_event(0x0002, 0, 0, 0, IntPtr.Zero);
    Thread.Sleep(60);
    Native.mouse_event(0x0004, 0, 0, 0, IntPtr.Zero);
    Thread.Sleep(250);
}

int WaitDocCount(int target, int timeoutMs = 20000)
{
    var end = Environment.TickCount + timeoutMs;
    var count = ListCount("DocList");
    while (Environment.TickCount < end && count < target)
    {
        Thread.Sleep(300);
        count = ListCount("DocList");
    }
    return count;
}

// ---- 内嵌 IFileDialog（#32770 子窗口）----

AutomationElement? Dialog() =>
    root.FindFirst(TreeScope.Descendants, new AndCondition(
        new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Window),
        new PropertyCondition(AutomationElement.ClassNameProperty, "#32770")));

AutomationElement? DialogEdit(AutomationElement dlg)
{
    foreach (var id in new[] { "1148", "1152" })
    {
        var hit = dlg.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.AutomationIdProperty, id));
        if (hit is not null) return hit;
    }
    return dlg.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit));
}

void SendWaitSta(string text)
{
    var t = new Thread(() => SendKeys.SendWait(text));
    t.SetApartmentState(ApartmentState.STA);
    t.Start();
    t.Join();
}

bool SetPath(AutomationElement dlg, string path, string label)
{
    var hwndDlg = new IntPtr(dlg.Current.NativeWindowHandle);
    var target = IntPtr.Zero;
    foreach (var id in new[] { 1148, 1152 })
    {
        var h = Native.GetDlgItem(hwndDlg, id);
        if (h != IntPtr.Zero) { target = h; break; }
    }
    if (target == IntPtr.Zero) { Log(label + ": no filename control"); return false; }
    if (!Native.GetWindowRect(target, out var rect)) { Log(label + ": no rect"); return false; }
    var cx = (rect.Left + rect.Right) / 2;
    var cy = (rect.Top + rect.Bottom) / 2;
    Log(label + $": click filename box at ({cx},{cy})");

    foreach (var e in dlg.FindAll(TreeScope.Descendants, Condition.TrueCondition).Cast<AutomationElement>().Take(80))
    {
        try { Log(label + ": UIA " + e.Current.ControlType.ProgrammaticName + " name='" + e.Current.Name + "' id='" + e.Current.AutomationId + "' class='" + e.Current.ClassName + "' focus=" + e.Current.HasKeyboardFocus); } catch { }
    }
    Native.Topmost(hwndDlg);            // 用户可能把浏览器盖在上面；把对话框提到最前
    var dialogFocus = Native.ForceForeground(hwndDlg);
    var editTarget = Native.FindWindowEx(target, IntPtr.Zero, "Edit", null);
    var setTarget = editTarget != IntPtr.Zero ? editTarget : target;
    var setText = Native.SetWindowText(setTarget, path);
    var uiaEdit = dlg.FindFirst(TreeScope.Descendants, new AndCondition(
        new PropertyCondition(AutomationElement.ClassNameProperty, "Edit"),
        new PropertyCondition(AutomationElement.AutomationIdProperty, target == Native.GetDlgItem(hwndDlg, 1152) ? "1152" : "1148")));
    var uiaSet = false;
    if (uiaEdit is not null)
    {
        try { ((ValuePattern)uiaEdit.GetCurrentPattern(ValuePattern.Pattern)).SetValue(path); uiaSet = true; }
        catch
        {
            try
            {
                var eh = new IntPtr(uiaEdit.Current.NativeWindowHandle);
                if (eh != IntPtr.Zero) { Native.SetFocus(eh); Native.SetWindowText(eh, path); uiaSet = true; }
            }
            catch { }
        }
    }
    Log(label + ": dialogForceForeground=" + dialogFocus + " SetWindowText=" + setText + " uiaSet=" + uiaSet + " target=" + setTarget + " editTarget=" + editTarget);
    Thread.Sleep(400);
    SendWaitSta("%n");
    Thread.Sleep(300);
    SendWaitSta("^{A}");
    Thread.Sleep(150);
    var paste = new Thread(() =>
    {
        try { Clipboard.SetText(path); } catch { }
        SendKeys.SendWait("^{A}");
        Thread.Sleep(100);
        SendKeys.SendWait("^{V}");
    });
    paste.SetApartmentState(ApartmentState.STA);
    paste.Start();
    paste.Join();
    Thread.Sleep(500);
    ClickAt(cx, cy);                    // 真实鼠标点击：激活对话框并聚焦文件名框
    Thread.Sleep(400);
    var edit = DialogEdit(dlg);
    if (edit is not null)
    {
        try
        {
            ((ValuePattern)edit.GetCurrentPattern(ValuePattern.Pattern)).SetValue(path);
            Log(label + ": set filename via UIA ValuePattern");
        }
        catch (Exception ex)
        {
            Log(label + ": UIA set failed, fallback SendKeys: " + ex.Message);
            SendWaitSta("^{A}");
            Thread.Sleep(150);
            SendWaitSta(path);
        }
    }
    else
    {
        SendWaitSta("^{A}");
        Thread.Sleep(150);
        SendWaitSta(path);
    }
    Thread.Sleep(600);
    Shoot(label + "-typed");
    return true;
}

bool ConfirmDialog(string label)
{
    var dlg = Dialog();
    if (dlg is null) { Log(label + ": dialog gone before confirm"); return true; }
    var ok = dlg.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.AutomationIdProperty, "1"));
    if (ok is null) { Log(label + ": OK button not found"); return false; }
    var r = ok.Current.BoundingRectangle;
    Log(label + $": OK button \"{ok.Current.Name}\" at ({r.Left},{r.Top},{r.Width},{r.Height})");
    ClickAt((int)(r.Left + r.Width / 2), (int)(r.Top + r.Height / 2));
    var end = Environment.TickCount + 10000;
    while (Environment.TickCount < end)
    {
        if (Dialog() is null) { Log(label + ": dialog closed"); return true; }
        Thread.Sleep(250);
    }
    Log(label + ": dialog still open after OK click");
    Shoot(label + "-stuck");
    return false;
}

void Shoot(string label)
{
    try
    {
        var dlg = Dialog();
        if (dlg is null) return;
        var r = dlg.Current.BoundingRectangle;
        Log($"dialog rect=({r.Left},{r.Top},{r.Right},{r.Bottom}) screen=({Native.Screen()})");
        {
            var vs = Native.VirtualScreen();
            using var full = new System.Drawing.Bitmap(vs.Width, vs.Height);
            using (var g2 = System.Drawing.Graphics.FromImage(full))
                g2.CopyFromScreen(vs.Left, vs.Top, 0, 0, new System.Drawing.Size(vs.Width, vs.Height));
            var f = Path.Combine(workDir, "full-" + label + ".png");
            full.Save(f, System.Drawing.Imaging.ImageFormat.Png);
            Log("fullscreen=" + f);
        }
        var w = (int)r.Width;
        var h = (int)r.Height;
        if (w <= 0 || h <= 0) return;
        using var bmp = new System.Drawing.Bitmap(w, h);
        using (var g = System.Drawing.Graphics.FromImage(bmp))
            g.CopyFromScreen((int)r.Left, (int)r.Top, 0, 0, new System.Drawing.Size(w, h));
        var file = Path.Combine(workDir, "picker-" + label + ".png");
        bmp.Save(file, System.Drawing.Imaging.ImageFormat.Png);
        Log("screenshot=" + file);
    }
    catch (Exception ex) { Log("screenshot failed: " + ex.Message); }
}

bool DrivePicker(string path, string label, int timeoutMs = 12000)
{
    var dlg = WaitFor(Dialog, label + ": dialog", timeoutMs);
    if (dlg is null) return false;
    Log($"{label}: dialog=\"{dlg.Current.Name}\"");
    if (!SetPath(dlg, path, label)) return false;
    return ConfirmDialog(label);
}

void Dump()
{
    var dlg = Dialog();
    if (dlg is null) { Log("no dialog"); return; }
    Log("dialog class=" + dlg.Current.ClassName + " name=" + dlg.Current.Name);
    foreach (AutomationElement e in dlg.FindAll(TreeScope.Descendants, Condition.TrueCondition))
    {
        try
        {
            var pats = string.Join(",", e.GetSupportedPatterns().Select(p => p.ProgrammaticName.Replace("PatternIdentifiers.Pattern", "")));
            Log($"  ct={e.Current.ControlType.ProgrammaticName} id={e.Current.AutomationId} name=\"{e.Current.Name}\" class={e.Current.ClassName} offscreen={e.Current.IsOffscreen} patterns=[{pats}]");
        }
        catch { }
    }
}

var failures = new List<string>();
void Check(string label, bool ok, string detail)
{
    Log((ok ? "PASS " : "FAIL ") + label + " :: " + detail);
    if (!ok) failures.Add(label);
}

try
{
    Invoke(WaitFor(() => ByButton("IADE"), "nav IADE"), "nav IADE", 1500);
    var importButton = WaitFor(() => ByButton("Import IADE file"), "IADE page");
    Check("iade-page", importButton is not null, "Import IADE file=" + (importButton is not null));
    Log("status@entry=" + Status());
    var docsStart = ListCount("DocList");
    Log("docs@entry=" + docsStart);

    if (dumpMode)
    {
        Invoke(importButton, "import file");
        Thread.Sleep(2000);
        Dump();
        File.WriteAllText(Path.Combine(workDir, "run.log"), log.ToString(), new UTF8Encoding(false));
        process.Kill();
        return 9;
    }

    // ---- 1) 文件选择器导入 60 段落样本 ----
    Invoke(importButton, "import file");
    var imported = DrivePicker(manyBlocks, "import-file");
    var docsAfter = WaitDocCount(docsStart + 1, 15000);
    Check("import-file-picker", imported && docsAfter > docsStart, $"driven={imported} docs {docsStart}->{docsAfter} status=\"{Status()}\"");

    // ---- 2) 搜索分页 ----
    SetText("SearchBox", "NEEDLE");
    Invoke(WaitFor(() => ByButton("搜索"), "search button"), "search");
    var page1 = Status();
    var hits1 = ListCount("HitsList");
    Invoke(ByButton("下一页"), "next page");
    var page2 = Status();
    var hits2 = ListCount("HitsList");
    Invoke(ByButton("下一页"), "next page (again)");
    var page3 = Status();
    Log($"search.page1 status=\"{page1}\" hits={hits1}");
    Log($"search.page2 status=\"{page2}\" hits={hits2}");
    Log($"search.page3 status=\"{page3}\" hits={ListCount("HitsList")}");
    Check("search-pagination", page1.Contains("/60") && page2.Contains("/60") && hits1 > 0 && hits2 > 0 && page1 != page2,
        $"p1=\"{page1}\" p2=\"{page2}\" p3=\"{page3}\"");

    // ---- 3) 修复工作区（先删一份块缓存，逼它重建）----
    var workspace = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "NFStudio", "iade", "workspace.json");
    var blockDir = Path.Combine(Path.GetDirectoryName(workspace)!, "blocks");
    var docName = "<unknown>";
    var deleted = 0;
    if (File.Exists(workspace))
    {
        var doc = System.Text.Json.JsonDocument.Parse(File.ReadAllText(workspace, Encoding.UTF8));
        foreach (var d in doc.RootElement.GetProperty("documents").EnumerateArray())
        {
            var name = d.GetProperty("name").GetString() ?? "";
            if (!name.StartsWith("many-blocks")) continue;
            docName = name;
            var id = d.GetProperty("id").GetString() ?? "";
            foreach (var f in Directory.GetFiles(blockDir, id + "*"))
            {
                File.Delete(f);
                deleted++;
            }
        }
    }
    Log($"repair.fixture doc={docName} deletedBlockCaches={deleted}");
    Invoke(ByButton("修复工作区"), "repair", 1200);
    var repairStatus = Status();
    Check("repair-workspace", repairStatus.StartsWith("修复：") && !repairStatus.Contains("重建 0 个"),
        $"deleted={deleted} status=\"{repairStatus}\"");

    // ---- 4) 资产导出（文件夹选择器）----
    var before = Directory.GetFiles(assetOut);
    Invoke(ByButton("导出资产…"), "export asset");
    var assetDriven = DrivePicker(assetOut, "export-asset");
    Thread.Sleep(1500);
    var assetStatus = Status();
    var after = Directory.GetFiles(assetOut);
    Check("export-asset-picker", assetDriven && after.Length > before.Length,
        $"driven={assetDriven} status=\"{assetStatus}\" files={after.Length}");
    foreach (var f in after) Log("asset.file=" + f + " (" + new FileInfo(f).Length + " bytes)");
    Log("status@final=" + Status());
}
catch (Exception ex)
{
    Log("EXCEPTION " + ex.GetType().Name + ": " + ex.Message);
    failures.Add("exception");
}
finally
{
    try { process.Kill(); } catch { }
}

File.WriteAllText(Path.Combine(workDir, "run.log"), log.ToString(), new UTF8Encoding(false));
Log("RESULT=" + (failures.Count == 0 ? "ok" : "fail:" + string.Join(",", failures)));
return failures.Count == 0 ? 0 : 3;

static class Native
{
    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left, Top, Right, Bottom; }

    [DllImport("user32.dll")]
    public static extern IntPtr GetDlgItem(IntPtr hDlg, int nIDDlgItem);

    [DllImport("user32.dll")]
    public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int GetWindowTextW(IntPtr hWnd, StringBuilder text, int max);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern IntPtr SendMessage(IntPtr hWnd, uint msg, IntPtr wParam, string lParam);

    [DllImport("user32.dll")]
    public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);

    public static void SendMessageString(IntPtr hWnd, uint msg, IntPtr wParam, string text) =>
        SendMessage(hWnd, msg, wParam, text);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int GetClassNameW(IntPtr hWnd, StringBuilder text, int max);

    public static string GetWindowText(IntPtr hWnd)
    {
        var sb = new StringBuilder(512);
        GetWindowTextW(hWnd, sb, sb.Capacity);
        return sb.ToString();
    }

    public static string ClassName(IntPtr hWnd) => ClassOf(hWnd);

    static string ClassOf(IntPtr hWnd)
    {
        var sb = new StringBuilder(256);
        GetClassNameW(hWnd, sb, sb.Capacity);
        return sb.ToString();
    }

    public static IntPtr FindFirstEdit(IntPtr parent)
    {
        IntPtr found = IntPtr.Zero;
        EnumChildWindows(parent, (h, _) =>
        {
            if (ClassOf(h) == "Edit") { found = h; return false; }
            return true;
        }, IntPtr.Zero);
        return found;
    }

    delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")]
    static extern bool EnumChildWindows(IntPtr hWndParent, EnumProc callback, IntPtr lParam);

    [DllImport("user32.dll")]
    public static extern bool SetForegroundWindow(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern bool SetProcessDpiAwarenessContext(IntPtr value);

    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr hWnd);

    [DllImport("kernel32.dll")]
    public static extern uint GetCurrentThreadId();

    [DllImport("user32.dll")]
    public static extern void keybd_event(byte vk, byte scan, uint flags, IntPtr extra);

    public static void AltTab()
    {
        keybd_event(0x12, 0, 0, IntPtr.Zero);      // ALT down
        Thread.Sleep(60);
        keybd_event(0x09, 0, 0, IntPtr.Zero);      // TAB down
        Thread.Sleep(60);
        keybd_event(0x09, 0, 2, IntPtr.Zero);      // TAB up
        Thread.Sleep(60);
        keybd_event(0x12, 0, 2, IntPtr.Zero);      // ALT up
        Thread.Sleep(400);
    }

    [DllImport("user32.dll")]
    public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool attach);

    [DllImport("user32.dll")]
    public static extern bool BringWindowToTop(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern IntPtr SetFocus(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern void SwitchToThisWindow(IntPtr hWnd, bool altTab);

    public static bool ForceForeground(IntPtr hWnd)
    {
        var fg = GetForegroundWindow();
        GetWindowThreadProcessId(fg, out _);
        var fgThread = GetWindowThreadProcessId(fg, out _);
        var myThread = GetCurrentThreadId();
        var attached = false;
        try
        {
            if (fgThread != myThread) attached = AttachThreadInput(myThread, fgThread, true);
            SwitchToThisWindow(hWnd, true);
            BringWindowToTop(hWnd);
            SetForegroundWindow(hWnd);
            SetFocus(hWnd);
        }
        finally
        {
            if (attached) AttachThreadInput(myThread, fgThread, false);
        }
        return GetForegroundWindow() == hWnd;
    }

    [DllImport("user32.dll")]
    public static extern bool IsIconic(IntPtr hWnd);

    [DllImport("user32.dll")]
    public static extern bool ShowWindow(IntPtr hWnd, int cmd);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern bool SetWindowText(IntPtr hWnd, string text);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string? cls, string? title);

    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll")]
    static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);

    public static string ForegroundProcess()
    {
        var h = GetForegroundWindow();
        GetWindowThreadProcessId(h, out var pid);
        return h + "/pid" + pid;
    }

    public static string RectOf(IntPtr h)
    {
        return GetWindowRectV(h, out var r) ? $"({r.Left},{r.Top},{r.Right},{r.Bottom})" : "n/a";
    }

    [DllImport("user32.dll")]
    static extern bool SetWindowPos(IntPtr hWnd, IntPtr insertAfter, int x, int y, int cx, int cy, uint flags);

    public static void Topmost(IntPtr hWnd) => SetWindowPos(hWnd, new IntPtr(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040);

    public static void Normal(IntPtr hWnd) => SetWindowPos(hWnd, new IntPtr(-2), 0, 0, 0, 0, 0x0001 | 0x0002);

    [StructLayout(LayoutKind.Sequential)]
    public struct RECTV { public int Left, Top, Right, Bottom; }

    [DllImport("user32.dll")]
    public static extern int GetSystemMetrics(int index);

    [DllImport("user32.dll", EntryPoint = "GetWindowRect")]
    public static extern bool GetWindowRectV(IntPtr hWnd, out RECTV rect);

    public static string Screen() => GetSystemMetrics(0) + "x" + GetSystemMetrics(1);

    public static (int Left, int Top, int Width, int Height) VirtualScreen()
    {
        var l = GetSystemMetrics(76);
        var t = GetSystemMetrics(77);
        var w = GetSystemMetrics(78);
        var h = GetSystemMetrics(79);
        return (l, t, w, h);
    }

    [DllImport("user32.dll")]
    public static extern bool SetCursorPos(int x, int y);

    [DllImport("user32.dll")]
    public static extern void mouse_event(uint flags, uint dx, uint dy, uint data, IntPtr extra);
}
