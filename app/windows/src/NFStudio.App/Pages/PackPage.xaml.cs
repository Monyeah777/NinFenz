using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class PackPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly PackStore _store = new();

    public PackPage()
    {
        InitializeComponent();
        RootText.Text = _store.Root;
        Refresh();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Refresh();

    private async void OnInstall(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            var picker = new Windows.Storage.Pickers.FolderPicker();
            picker.FileTypeFilter.Add("*");
            WindowInterop.InitializePicker(picker, this);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) return;
            try
            {
                var response = _svc.PackInstaller.Require().Install(folder.Path, _store.Root);
                StatusText.Text = response.Ok ? "已安装 Pack" : (response.Error?.Code + ": " + response.Error?.Message);
                Refresh();
            }
            catch (Exception ex)
            {
                StatusText.Text = "安装失败：" + ex.Message;
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnInstall"); }
    }

    private void Refresh()
    {
        var packs = _store.List();
        PackList.Items.Clear();
        foreach (var pack in packs) PackList.Items.Add(pack.Title + " · " + pack.Version + " · " + pack.Id);
        StatusText.Text = packs.Count == 0 ? "没有 Pack。" : packs.Count + " 个 Pack";
    }
}
