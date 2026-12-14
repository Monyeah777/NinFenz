using Microsoft.UI.Xaml;

namespace NFStudio.App;

/// <summary>按控件所属窗口取 HWND，避免多窗口时所有选择器都挂到第一个窗口。</summary>
public static class WindowInterop
{
    public static IntPtr HwndFor(FrameworkElement element)
    {
        try
        {
            var id = element.XamlRoot?.ContentIslandEnvironment?.AppWindowId;
            return id is null ? IntPtr.Zero : Microsoft.UI.Win32Interop.GetWindowFromWindowId(id.Value);
        }
        catch
        {
            return IntPtr.Zero;
        }
    }

    /// <summary>给 FileOpenPicker/FileSavePicker/FolderPicker 绑定所属窗口；取不到 HWND 时不动。</summary>
    public static void InitializePicker(object picker, FrameworkElement element)
    {
        var hwnd = HwndFor(element);
        if (hwnd != IntPtr.Zero) WinRT.Interop.InitializeWithWindow.Initialize(picker, hwnd);
    }
}
