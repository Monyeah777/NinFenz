using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.CommandPalette;

namespace NFStudio.App.Pages;

public sealed partial class CommandPalettePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly StudioWorkspace _workspace = new();
    private readonly CommandPalettePageViewModel _vm = new();

    public CommandPalettePage()
    {
        InitializeComponent();
        Show(_workspace.Commands(""));
        RecentText.Text = CommandHistory.Recent().Count == 0 ? "" : UxText.Format("UxCode_CommandPalette_RecentFormat",
            string.Join(" · ", CommandHistory.Recent()));
        LoadCapabilityCatalog();
        LoadMyActions();
    }

    private void LoadCapabilityCatalog()
    {
        try
        {
            var catalog = CapabilityCatalog.LoadDefault();
            _vm.AcceptCatalog(catalog);
            CapabilityMetaText.Text = UxText.Format("UxCode_CommandPalette_CatalogMetaFormat",
                catalog.Entries.Count, catalog.RegistryVersion, catalog.RegistryDigest[..16]);
            ShowCapabilities("");
        }
        catch (Exception ex)
        {
            _vm.ClearCatalog();
            CapabilityList.Items.Clear();
            CapabilityMetaText.Text = UxText.Format("UxCode_CommandPalette_CatalogUnavailableFormat", ex.Message);
            CapabilityDetailBox.Text = UxText.Get("UxCode_CommandPalette_CatalogNotLoaded");
        }
    }

    private void OnCapabilityQueryChanged(AutoSuggestBox sender, AutoSuggestBoxTextChangedEventArgs args)
    {
        if (args.Reason == AutoSuggestionBoxTextChangeReason.UserInput)
            ShowCapabilities(sender.Text);
    }

    private void ShowCapabilities(string query)
    {
        _vm.BeginCapabilities();
        try
        {
            CapabilityList.Items.Clear();
            CapabilityDetailBox.Text = "";
            var catalog = _vm.Catalog;
            if (catalog is null) return;
            _vm.SearchCapabilities(query);
            foreach (var cap in _vm.ShownCapabilities)
            {
                var capability = cap.Capability ?? UxText.Get("UxCode_CommandPalette_CapabilityReadOnlyNoBucket");
                var dep = cap.Deprecated ? " [deprecated→" + (cap.ReplacedBy ?? "-") + "]" : "";
                CapabilityList.Items.Add("[" + cap.Risk + "] " + cap.Name + dep + " · " + capability
                    + " · " + string.Join("/", cap.Surfaces));
            }
            CapabilityMetaText.Text = UxText.Format("UxCode_CommandPalette_CapabilitySearchMetaFormat",
                _vm.ShownCapabilities.Count, catalog.Entries.Count, catalog.RegistryVersion, catalog.RegistryDigest[..16]);
        }
        finally
        {
            _vm.EndCapabilities();
        }
    }

    private void OnCapabilitySelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_vm.FillingCapabilities) return;
        var index = CapabilityList.SelectedIndex;
        if (index < 0 || index >= _vm.ShownCapabilities.Count) return;
        CapabilityDetailBox.Text = _vm.CapabilityAt(index).Describe();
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
        PlanBox.Text = CommandPalettePlanJson.PlanText(CommandPlanCompiler.Compile(routes));
        StatusText.Text = UxText.Get("UxCode_CommandPalette_PlanGeneratedNotExecuted");
    }

    private void OnValidatePlan(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        if (PlanBox.Text.Length == 0) { StatusText.Text = UxText.Get("UxCode_CommandPalette_PlanNotGenerated"); return; }
        try
        {
            var plan = CommandPalettePlanJson.Parse(PlanBox.Text);
            var response = plan is null ? null : _svc.Agent.Require().CheckPlanObject(CommandPalettePlanJson.PlanObject(plan));
            StatusText.Text = response?.Ok == true ? UxText.Get("UxCode_CommandPalette_PlanValidated") : (UxText.ErrorStatus(response?.Error?.Code, response?.Error?.Message, response?.Error?.Fix));
        }
        catch (Exception ex) { StatusText.Text = UxText.Get("UxCode_CommandPalette_PlanParseFailedPrefix") + ex.Message; }
    }


    private void LoadMyActions()
    {
        MyActionsList.Items.Clear();
        if (!_svc.Ensure()) { MyActionsMetaText.Text = UxText.Get("UxCode_CommandPalette_MyActionsUnavailablePrefix") + _svc.Error; return; }
        var r = _svc.MyActions.Require().List();
        if (!r.Ok) { MyActionsMetaText.Text = UxText.Get("UxCode_CommandPalette_MyActionsUnavailablePrefix") + (r.Error?.Code ?? "NF-E") + " " + (r.Error?.Message ?? "") + " · " + (r.Error?.Fix ?? ""); return; }
        var view = CommandPaletteViewParser.MyActions(r) ?? new CommandPaletteMyActionsView();
        foreach (var a in view.Actions)
        {
            MyActionsList.Items.Add(UxText.Format("UxCode_CommandPalette_MyActionRowFormat",
                a.Id, a.Name, a.Version, a.StepCount, a.WriteStepCount, a.ActionDigest));
        }
        MyActionsMetaText.Text = UxText.Format("UxCode_CommandPalette_MyActionsMetaFormat",
            view.Shown, view.Total, view.InvalidCount, view.ListDigest);
    }

    private void OnMyActionsRefresh(object sender, RoutedEventArgs e) => LoadMyActions();

    private void OnMyActionsOpen(object sender, RoutedEventArgs e) => Frame.Navigate(typeof(MyActionsPage), ServiceGraph.Current);

    private void OnMyActionOpen(object sender, ItemClickEventArgs e) => Frame.Navigate(typeof(MyActionsPage), ServiceGraph.Current);

    private void Show(IReadOnlyList<StudioRoute> routes)
    {
        CommandList.Items.Clear();
        foreach (var route in routes) CommandList.Items.Add(route.Title + "  ·  " + route.Id);
        StatusText.Text = UxText.Format("UxCode_CommandPalette_CommandCountFormat", routes.Count);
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
            "my-actions" => typeof(MyActionsPage),
            _ => null
        };
        if (page is null) { StatusText.Text = UxText.Format("UxCode_CommandPalette_RouteNotWiredFormat", id); return false; }
        Frame.Navigate(page);
        return true;
    }
}
