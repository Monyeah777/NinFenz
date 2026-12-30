using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class DeliveryPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public string DefaultRoot { get; } = NFStudio.App.Core.HomePaths.DataHome();

    public DeliveryPage()
    {
        InitializeComponent();
        PageTitleText.Text = PageCopy.DeliveryTitle;
        AssemblyLabel.Text = UxText.Get("UxCode_Studio_AssemblyLabel");
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(IncludeAssembly, AssemblyLabel.Text);
        ArchivePath.Header = UxText.Get("UxCode_Studio_ZipLabel");
        BrowseArchive.Content = NFStudio.App.Core.HomeCopy.Browse();
        VerifyArchive.Content = UxText.Get("UxCode_Studio_VerifyZip");
        ReplayArchive.Content = UxText.Get("UxCode_Studio_ReplayZip");
        BrowseArchive.Click += (_, _) => _ = BrowseAsync();
        VerifyArchive.Click += (_, _) => _ = ProcessAsync("verify");
        ReplayArchive.Click += (_, _) => _ = ProcessAsync("replay");
        ArchivePath.TextChanged += (_, _) => { if (MakePackage.IsEnabled) StatusText.Text = ""; };
    }

    private async Task BrowseAsync()
    {
        try
        {
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".zip");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is not null) ArchivePath.Text = file.Path;
        }
        catch (Exception ex) { ShowError(ex); }
    }

    private void ShowError(Exception ex)
    {
        NFStudio.App.Core.StartupDiag.WriteCrash(ex, "delivery");
        StatusText.Text = UxText.Get("UxCode_Studio_ZipError");
    }

    private void OnCreate(object sender, RoutedEventArgs e) => _ = ProcessAsync("create");

    private async Task ProcessAsync(string action)
    {
        if (!MakePackage.IsEnabled) return;
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var lease = PageOps.Begin();
        var delivery = _svc.Delivery.Require();
        var root = RootBox.Text.Trim();
        var path = ArchivePath.Text.Trim();
        var version = BuildInfo.Display;
        try
        {
            MakePackage.IsEnabled = ArchivePath.IsEnabled = VerifyArchive.IsEnabled =
                ReplayArchive.IsEnabled = BrowseArchive.IsEnabled = false;
            IncludeAssembly.IsEnabled = RootBox.IsEnabled = FormatsBox.IsEnabled = TitleBox.IsEnabled = CoverBox.IsEnabled = false;
            StatusText.Text = UxText.Get("UxCode_Studio_WorkingZip");
            if (action == "create")
            {
                var workbench = _svc.Workbench.Require();
                if (workbench.CurrentOutput is not { } output) { StatusText.Text = workbench.OutputHint; return; }
                var formats = FormatsBox.Text.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
                var title = string.IsNullOrWhiteSpace(TitleBox.Text) ? output.Title : TitleBox.Text.Trim();
                var cover = CoverBox.Text.Trim();
                var include = IncludeAssembly.IsChecked == true;
                IncludeAssembly.IsChecked = false;
                if (include && output.Source is null) { StatusText.Text = UxText.Get("UxCode_Studio_NoSource"); return; }
                var result = await NFStudio.App.Core.BackgroundWork.Run(() => delivery.Create(title, output.Markdown,
                    root, formats, cover, version, source: include ? output.Source : null));
                if (!PageOps.IsCurrent(lease)) return;
                ArchivePath.Text = result.PackagePath;
                StatusText.Text = result.Ok
                    ? UxText.Format("UxCode_Delivery_GeneratedFormat", result.PackagePath, result.Message)
                    : UxText.Format("UxCode_Delivery_IncompleteFormat", result.PackagePath, result.Message);
                StatusText.Text += "\n" + UxText.Get("UxCode_Polish_Local");
            }
            else
            {
                var check = await NFStudio.App.Core.BackgroundWork.Run(() => action == "verify" ? delivery.Verify(path) : delivery.Replay(path, root, version));
                if (!PageOps.IsCurrent(lease)) return;
                StatusText.Text = path + "\n" + check.Message;
                if (action == "replay")
                    StatusText.Text += "\n→ " + (check.NewPackage ?? root);
                StatusText.Text += "\n" + UxText.Get("UxCode_Polish_Local");
            }
            HistoryText.Text = UxText.Format("UxCode_Delivery_HistoryFormat", string.Join("\n", delivery.History(root).Take(5)));
        }
        catch (Exception ex) { if (PageOps.IsCurrent(lease)) ShowError(ex); }
        finally
        {
            MakePackage.IsEnabled = ArchivePath.IsEnabled = VerifyArchive.IsEnabled =
                ReplayArchive.IsEnabled = BrowseArchive.IsEnabled = true;
            IncludeAssembly.IsEnabled = RootBox.IsEnabled = FormatsBox.IsEnabled = TitleBox.IsEnabled = CoverBox.IsEnabled = true;
        }
    }
}
