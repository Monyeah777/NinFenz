using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class SecurityPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly SecurityService _service = new();

    public SecurityPage()
    {
        InitializeComponent();
        RedactedCopy.Header = UxText.Get("UxCode_Polish_Redacted");
        InputBox.TextChanged += (_, _) =>
        {
            RedactedCopy.Text = StatusText.Text = "";
            RedactedCopy.Visibility = Visibility.Collapsed;
        };
    }

    private void OnScan(object sender, RoutedEventArgs e)
    {
        var scan = _service.Scan(InputBox.Text);
        StatusText.Text = scan.Safe ? UxText.Get("UxCode_Security_NoInjectionFound") : string.Join(UxText.Get("UxCode_PageUi_ListSeparator"), scan.Issues);
    }

    private void OnRedact(object sender, RoutedEventArgs e)
    {
        RedactedCopy.Text = _service.Redact(InputBox.Text);
        RedactedCopy.Visibility = Visibility.Visible;
        RedactedCopy.Focus(FocusState.Programmatic);
        RedactedCopy.SelectAll();
    }

    private void OnCapabilities(object sender, RoutedEventArgs e)
    {
        StatusText.Text = "project-validate=" + _service.Allow("project-validate") +
            " / build-incremental=" + _service.Allow("build-incremental") +
            " / export=" + _service.Allow("export") +
            " / network=" + _service.Allow("project-validate", true);
    }
}
