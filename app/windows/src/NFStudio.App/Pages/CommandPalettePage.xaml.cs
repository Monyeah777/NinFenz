using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class CommandPalettePage : Page
{
    private readonly StudioWorkspace _workspace = new();

    public CommandPalettePage()
    {
        InitializeComponent();
        Show(_workspace.Commands(""));
    }

    private void OnQuery(AutoSuggestBox sender, AutoSuggestBoxQuerySubmittedEventArgs args) => Show(_workspace.Commands(args.QueryText));

    private void Show(IReadOnlyList<StudioRoute> routes)
    {
        CommandList.Items.Clear();
        foreach (var route in routes) CommandList.Items.Add(route.Title + "  ·  " + route.Id);
        StatusText.Text = routes.Count + " 个命令";
    }

    private void OnOpen(object sender, ItemClickEventArgs e)
    {
        var text = e.ClickedItem as string ?? "";
        var route = _workspace.Commands("").FirstOrDefault(r => (r.Title + "  ·  " + r.Id) == text);
        if (route is null) return;
        var page = route.Id switch
        {
            "library.home" => typeof(LibraryPage),
            "library.search" => typeof(SearchPage),
            "capture.import" => typeof(ImportPage),
            "author.editor" => typeof(EditorPage),
            "author.reader" => typeof(ReaderPage),
            "author.flow" => typeof(OutlinePage),
            "assemble.export" => typeof(ExportPage),
            "packs.center" => typeof(PackPage),
            "automate.batch" => typeof(BatchPage),
            "automate.ccos" => typeof(CcosPage),
            "review.review" => typeof(ReviewPage),
            "review.validation" => typeof(ValidationPage),
            "share" => typeof(SharePage),
            "system.settings" => typeof(SettingsPage),
            _ => null
        };
        if (page is null) { StatusText.Text = route.Title + " 尚未接页面"; return; }
        Frame.Navigate(page);
    }
}
