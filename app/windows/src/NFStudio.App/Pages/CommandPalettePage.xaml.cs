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
        RecentText.Text = CommandHistory.Recent().Count == 0 ? "" : "最近：" + string.Join(" · ", CommandHistory.Recent());
    }

    private void OnQuery(AutoSuggestBox sender, AutoSuggestBoxQuerySubmittedEventArgs args)
    {
        var nl = CommandNl.Resolve(args.QueryText);
        if (nl is not null && Navigate(nl)) return;
        Show(_workspace.Commands(args.QueryText));
    }

    private void OnCompose(object sender, RoutedEventArgs e)
    {
        var routes = PlanRoutesBox.Text.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        PlanBox.Text = CommandPlanCompiler.Compile(routes).ToJsonString();
        StatusText.Text = "已生成计划；未执行";
    }

    private void OnValidatePlan(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        if (PlanBox.Text.Length == 0) { StatusText.Text = "先生成计划"; return; }
        try
        {
            var plan = System.Text.Json.Nodes.JsonNode.Parse(PlanBox.Text) as System.Text.Json.Nodes.JsonObject;
            var response = plan is null ? null : AppServices.Agent!.CheckPlanObject(plan);
            StatusText.Text = response?.Ok == true ? "计划通过校验" : (response?.Error?.Code + ": " + response?.Error?.Message);
        }
        catch (Exception ex) { StatusText.Text = "计划解析失败：" + ex.Message; }
    }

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
        CommandHistory.Record(route.Id);
        Navigate(route.Id);
    }

    private bool Navigate(string id)
    {
        var page = id switch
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
            "assemble.delivery" => typeof(DeliveryPage),
            "system.security" => typeof(SecurityPage),
            "system.migration" => typeof(MigrationPage),
            "sync.portable" => typeof(PortablePage),
            _ => null
        };
        if (page is null) { StatusText.Text = id + " 尚未接页面"; return false; }
        Frame.Navigate(page);
        return true;
    }
}
