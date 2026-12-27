using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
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

    public EvidenceDrawer()
    {
        InitializeComponent();
        Loaded += (_, _) =>
        {
            if (string.IsNullOrWhiteSpace(GuideKey)) return;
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
        _evidence = evidence ?? string.Empty;
        EvidenceText.Text = _evidence;
        CopyButton.Content = UxText.Get("UxCode_EvidenceDrawer_CopyButton");
        var has = !string.IsNullOrWhiteSpace(_evidence);
        Visibility = has ? Visibility.Visible : Visibility.Collapsed;
        if (!has) Drawer.IsExpanded = false;
    }

    /// <summary>Hide and clear the current evidence.</summary>
    public void Clear()
    {
        _evidence = string.Empty;
        EvidenceText.Text = string.Empty;
        Drawer.IsExpanded = false;
        Visibility = Visibility.Collapsed;
    }

    private void OnCopyClick(object sender, RoutedEventArgs e)
    {
        if (_evidence.Length == 0) return;
        var package = new DataPackage();
        package.SetText(_evidence);
        Clipboard.SetContent(package);
        CopyButton.Content = UxText.Get("UxCode_EvidenceDrawer_Copied");
    }
}
