using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Automation;
using NFStudio.App.Core;
using Windows.ApplicationModel.DataTransfer;

namespace NFStudio.App.Controls;

/// <summary>
/// UX P0-1: one shared collapsible evidence drawer. Status lines carry user language;
/// the detailed technical evidence (fingerprints, ids, raw field values) stays viewable
/// here, collapsed by default, with selectable text and an explicit copy action.
/// </summary>
public sealed partial class EvidenceDrawer : UserControl
{
    private string _evidence = string.Empty;
    private string? _pending;
    private string _captured = "";

    public EvidenceDrawer()
    {
        InitializeComponent();
        Pin.Content = UxText.Get("UxCode_Polish_Pin");
        ExcerptButton.Content = UxText.Get("UxCode_Polish_Excerpt");
        AutomationProperties.SetName(Pin, (string)Pin.Content);
        AutomationProperties.SetName(ExcerptButton, (string)ExcerptButton.Content);
        EvidenceText.SelectionChanged += (_, _) => ExcerptButton.IsEnabled = EvidenceText.SelectedText.Length > 0;
        ExcerptButton.IsEnabled = false;
        Loaded += (_, _) =>
        {
            if (string.IsNullOrWhiteSpace(GuideKey)) return;
            Pin.Visibility = Visibility.Collapsed;
            Drawer.Header = UxText.Get("UxCode_Studio_GuideHeader");
            Show(UxText.Get(GuideKey) + Environment.NewLine + Reference);
        };
    }

    public string? GuideKey { get; set; }
    public string Reference { get; set; } = "";

    /// <summary>True when there is evidence text to show.</summary>
    public bool HasEvidence => _evidence.Length > 0;

    /// <summary>The full, unmodified technical evidence last handed to the drawer.</summary>
    public string Evidence => _evidence;

    /// <summary>Show evidence in the collapsible drawer; an empty value collapses it again.</summary>
    public void Show(string evidence)
    {
        if (Pin.IsChecked == true)
        {
            _pending = evidence ?? "";
            Snapshot.Text = _captured + " · " + UxText.Get("UxCode_Polish_Pending");
            return;
        }
        _evidence = evidence ?? string.Empty;
        _captured = UxText.Format("UxCode_Polish_Captured", DateTime.Now.ToString("HH:mm:ss"), _evidence.Length);
        Snapshot.Text = _captured;
        EvidenceText.Text = _evidence;
        CopyButton.Content = UxText.Get("UxCode_Polish_Full");
        ToolTipService.SetToolTip(CopyButton, UxText.Get("UxCode_EvidenceDrawer_CopyButton"));
        AutomationProperties.SetName(CopyButton, (string)CopyButton.Content);
        var has = !string.IsNullOrWhiteSpace(_evidence);
        Visibility = has ? Visibility.Visible : Visibility.Collapsed;
        if (!has) Drawer.IsExpanded = false;
    }

    /// <summary>Hide and clear the current evidence.</summary>
    public void Clear()
    {
        if (Pin.IsChecked == true) { Show(""); return; }
        _evidence = string.Empty;
        EvidenceText.Text = string.Empty;
        Drawer.IsExpanded = false;
        Visibility = Visibility.Collapsed;
    }

    private void OnPin(object sender, RoutedEventArgs e)
    {
        if (Pin.IsChecked == true || _pending == null) return;
        var next = _pending;
        _pending = null;
        Show(next);
    }

    private void OnExcerpt(object sender, RoutedEventArgs e)
    {
        if (EvidenceText.SelectedText.Length == 0 || AppSettings.ScreenshotMode) return;
        try
        {
            var package = new DataPackage();
            package.SetText(EvidenceText.SelectedText);
            Clipboard.SetContent(package);
            Snapshot.Text = _captured + " · " + UxText.Get("UxCode_EvidenceDrawer_Copied");
        }
        catch (Exception) { Snapshot.Text = UxText.Get("UxCode_Polish_CopyFailed"); }
    }

    private void OnCopyClick(object sender, RoutedEventArgs e)
    {
        if (_evidence.Length == 0 || AppSettings.ScreenshotMode) return;
        var package = new DataPackage();
        package.SetText(_evidence);
        try { Clipboard.SetContent(package); }
        catch (Exception) { Snapshot.Text = UxText.Get("UxCode_Polish_CopyFailed"); return; }
        CopyButton.Content = UxText.Get("UxCode_EvidenceDrawer_Copied");
    }
}
