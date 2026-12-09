using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class PackPage : Page
{
    private readonly PackStore _store = new();

    public PackPage()
    {
        InitializeComponent();
        RootText.Text = _store.Root;
        Refresh();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Refresh();

    private void Refresh()
    {
        var packs = _store.List();
        PackList.Items.Clear();
        foreach (var pack in packs) PackList.Items.Add(pack.Title + " · " + pack.Version + " · " + pack.Id);
        StatusText.Text = packs.Count == 0 ? "没有 Pack。" : packs.Count + " 个 Pack";
    }
}
