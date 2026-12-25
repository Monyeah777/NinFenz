using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class CommandPalettePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly StudioWorkspace _workspace = new();
    private CapabilityCatalog? _catalog;
    private IReadOnlyList<StudioCapability> _shownCapabilities = Array.Empty<StudioCapability>();
    private bool _fillingCapabilities;

    public CommandPalettePage()
    {
        InitializeComponent();
        Show(_workspace.Commands(""));
        RecentText.Text = CommandHistory.Recent().Count == 0 ? "" : "最近：" + string.Join(" · ", CommandHistory.Recent());
        LoadCapabilityCatalog();
        LoadMyActions();
    }

    private void LoadCapabilityCatalog()
    {
        try
        {
            _catalog = CapabilityCatalog.LoadDefault();
            CapabilityMetaText.Text = _catalog.Entries.Count + " 个能力 · " + _catalog.RegistryVersion
                + " · digest " + _catalog.RegistryDigest[..16] + "…";
            ShowCapabilities("");
        }
        catch (Exception ex)
        {
            _catalog = null;
            _shownCapabilities = Array.Empty<StudioCapability>();
            CapabilityList.Items.Clear();
            CapabilityMetaText.Text = "能力目录不可用（digest/文件校验失败）：" + ex.Message;
            CapabilityDetailBox.Text = "未加载任何能力；不会展示可能过期的菜单。";
        }
    }

    private void OnCapabilityQueryChanged(AutoSuggestBox sender, AutoSuggestBoxTextChangedEventArgs args)
    {
        if (args.Reason == AutoSuggestionBoxTextChangeReason.UserInput)
            ShowCapabilities(sender.Text);
    }

    private void ShowCapabilities(string query)
    {
        _fillingCapabilities = true;
        try
        {
            CapabilityList.Items.Clear();
            CapabilityDetailBox.Text = "";
            if (_catalog is null) return;
            _shownCapabilities = _catalog.Search(query);
            foreach (var cap in _shownCapabilities)
            {
                var capability = cap.Capability ?? "只读/无桶";
                var dep = cap.Deprecated ? " [deprecated→" + (cap.ReplacedBy ?? "-") + "]" : "";
                CapabilityList.Items.Add("[" + cap.Risk + "] " + cap.Name + dep + " · " + capability
                    + " · " + string.Join("/", cap.Surfaces));
            }
            CapabilityMetaText.Text = _shownCapabilities.Count + "/" + _catalog.Entries.Count
                + " 个能力匹配 · " + _catalog.RegistryVersion + " · digest "
                + _catalog.RegistryDigest[..16] + "…";
        }
        finally
        {
            _fillingCapabilities = false;
        }
    }

    private void OnCapabilitySelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_fillingCapabilities) return;
        var index = CapabilityList.SelectedIndex;
        if (index < 0 || index >= _shownCapabilities.Count) return;
        CapabilityDetailBox.Text = _shownCapabilities[index].Describe();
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
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        if (PlanBox.Text.Length == 0) { StatusText.Text = "先生成计划"; return; }
        try
        {
            var plan = System.Text.Json.Nodes.JsonNode.Parse(PlanBox.Text) as System.Text.Json.Nodes.JsonObject;
            var response = plan is null ? null : _svc.Agent.Require().CheckPlanObject(plan);
            StatusText.Text = response?.Ok == true ? "计划通过校验" : (response?.Error?.Code + ": " + response?.Error?.Message);
        }
        catch (Exception ex) { StatusText.Text = "计划解析失败：" + ex.Message; }
    }


    private void LoadMyActions()
    {
        MyActionsList.Items.Clear();
        if (!_svc.Ensure()) { MyActionsMetaText.Text = "我的动作不可用：" + _svc.Error; return; }
        var r = _svc.MyActions.Require().List();
        if (!r.Ok) { MyActionsMetaText.Text = "我的动作不可用：" + (r.Error?.Code ?? "NF-E") + " " + (r.Error?.Message ?? "") + " · " + (r.Error?.Fix ?? ""); return; }
        var res = r.Result;
        var shown = 0;
        if (res?["actions"] is System.Text.Json.Nodes.JsonArray arr)
        {
            foreach (var it in arr)
            {
                if (it is not System.Text.Json.Nodes.JsonObject a) continue;
                MyActionsList.Items.Add("[" + (a["id"]?.ToJsonString() ?? "").Trim('"') + "] " + (a["name"]?.ToJsonString() ?? "").Trim('"')
                    + " · v" + (a["version"]?.ToJsonString() ?? "?") + " · 步骤 " + (a["step_count"]?.ToJsonString() ?? "0")
                    + " · 写步骤 " + (a["write_step_count"]?.ToJsonString() ?? "0") + " · digest " + (a["action_digest"]?.ToJsonString() ?? "").Trim('"'));
                shown++;
            }
        }
        MyActionsMetaText.Text = "我的动作 " + shown + "/" + (res?["total"]?.ToJsonString() ?? "0") + " · invalid=" + (res?["invalid_count"]?.ToJsonString() ?? "0")
            + " · list_digest=" + (res?["list_digest"]?.ToJsonString() ?? "").Trim('"') + " · 点击条目进入我的动作页查看步骤与运行（写步骤必须逐个显式选中批准；不自动补 consent/confirm）";
    }

    private void OnMyActionsRefresh(object sender, RoutedEventArgs e) => LoadMyActions();

    private void OnMyActionsOpen(object sender, RoutedEventArgs e) => Frame.Navigate(typeof(MyActionsPage), ServiceGraph.Current);

    private void OnMyActionOpen(object sender, ItemClickEventArgs e) => Frame.Navigate(typeof(MyActionsPage), ServiceGraph.Current);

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
            "my-actions" => typeof(MyActionsPage),
            _ => null
        };
        if (page is null) { StatusText.Text = id + " 尚未接页面"; return false; }
        Frame.Navigate(page);
        return true;
    }
}
