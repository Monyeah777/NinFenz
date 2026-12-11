using System.Diagnostics;
using System.IO;
using System.Windows.Automation;

var exe = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "..", "src", "NFStudio.App", "bin", "x64", "Release", "net8.0-windows10.0.19041.0", "NFStudio.App.exe"));
if (!File.Exists(exe)) { Console.WriteLine("missing exe: " + exe); return 1; }
var psi = new ProcessStartInfo(exe) { UseShellExecute = false };
psi.Environment["NF_CORE_DLL"] = @"D:\NinFenz\app\core\target\release\nf_app_core.dll";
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
Console.WriteLine("modeBox=" + (ById("ModeBox") is not null));
AutomationElement? ById(string id) => root.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.AutomationIdProperty, id));
AutomationElement? ByName(string name) => root.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.NameProperty, name));
void Invoke(AutomationElement? element, string label)
{
    if (element is null) throw new InvalidOperationException(label + " missing");
    ((InvokePattern)element.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
    Thread.Sleep(800);
}
string Status(string id) => ById(id)?.Current.Name ?? "";
Console.WriteLine("newWindowButton=" + (ByName("New Window") is not null));
Invoke(ByName("Search"), "nav Search");
Console.WriteLine("searchPage=" + (ById("QueryBox") is not null));
Invoke(ByName("Commands"), "nav Commands");
Console.WriteLine("commandsStatus=" + Status("StatusText"));
Invoke(ByName("Packs"), "nav Packs");
Console.WriteLine("packsStatus=" + Status("StatusText"));
Invoke(ByName("Library"), "nav Library");
Console.WriteLine("libraryStatus=" + Status("StatusText"));
Invoke(ByName("Import"), "nav Import");
Invoke(ById("SampleButton"), "SampleButton");
Console.WriteLine("sampleStatus=" + Status("StatusText"));
Invoke(ByName("Editor"), "nav Editor");
var findBox = ById("FindBox");
var replaceBox = ById("ReplaceBox");
if (findBox is not null && replaceBox is not null)
{
    ((ValuePattern)findBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue("正文");
    ((ValuePattern)replaceBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue("内容");
    var replaceAll = ById("ReplaceAllButton") ?? ByName("Replace all");
    if (replaceAll is not null) Invoke(replaceAll, "Replace all");
    else Console.WriteLine("replaceAll=clipped");
}
Invoke(ById("BuildButton"), "BuildButton");
Console.WriteLine("buildStatus=" + Status("StatusText"));
var outDir = Path.Combine(Directory.GetCurrentDirectory(), ".nf-logs", "scratch", "ui-export-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(outDir);
Invoke(ByName("Reader"), "nav Reader");
Console.WriteLine("readerHasBody=" + ((ById("BodyText")?.Current.Name ?? "").Length > 0));
Invoke(ByName("Outline"), "nav Outline");
Console.WriteLine("outlineStatus=" + ((ById("StatusText")?.Current.Name ?? "")));
Invoke(ByName("Export"), "nav Export");
var outBox = ById("OutDirBox") ?? throw new InvalidOperationException("OutDirBox missing");
((ValuePattern)outBox.GetCurrentPattern(ValuePattern.Pattern)).SetValue(outDir);
Invoke(ById("ExportButton"), "ExportButton");
Console.WriteLine("exportStatus=" + Status("StatusText"));
if (!Directory.EnumerateFiles(outDir, "*.md", SearchOption.AllDirectories).Any()) { process.Kill(); return 3; }
Invoke(ByName("Validate"), "nav Validate");
Console.WriteLine("validationPage=" + (ById("PathBox") is not null));
Invoke(ByName("CCOS"), "nav CCOS");
Console.WriteLine("ccosPage=" + (ByName("Build CCOS task") is not null));
Invoke(ByName("AI"), "nav AI");
Console.WriteLine("aiPage=" + (ById("InstructionBox") is not null));
Invoke(ByName("IADE"), "nav IADE");
Console.WriteLine("iadePage=" + (ByName("Create IADE receipt") is not null));
Invoke(ByName("Perf"), "nav Perf");
Invoke(ByName("Style"), "nav Style");
Console.WriteLine("stylePage=" + (ById("FontSlider") is not null));
Console.WriteLine("perfPage=" + (ById("StatusText") is not null));
Invoke(ByName("Board"), "nav Board");
Console.WriteLine("boardSummary=" + ((ById("SummaryText")?.Current.Name ?? "")));
Invoke(ByName("Share"), "nav Share");
Console.WriteLine("sharePage=" + (ById("CopyButton") is not null));
Invoke(ByName("Backup"), "nav Backup");
Console.WriteLine("backupPage=" + (ById("StatusText") is not null));
Invoke(ByName("Settings"), "nav Settings");
Console.WriteLine("settingsVersion=" + Status("VersionText"));
process.CloseMainWindow();
Thread.Sleep(500);
if (!process.HasExited) process.Kill();
Console.WriteLine("ui-smoke: ok");
return 0;
