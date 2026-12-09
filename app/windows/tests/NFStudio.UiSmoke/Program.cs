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
foreach (var name in new[] { "Editor", "Import", "Export" })
{
    var condition = new PropertyCondition(AutomationElement.NameProperty, name);
    var element = root.FindFirst(TreeScope.Descendants, condition);
    if (element is null) { Console.WriteLine(name + "=missing"); continue; }
    ((InvokePattern)element.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
    Console.WriteLine(name + "=invoked");
    Thread.Sleep(400);
}
process.CloseMainWindow();
Thread.Sleep(500);
if (!process.HasExited) process.Kill();
Console.WriteLine("ui-smoke: ok");
return 0;
