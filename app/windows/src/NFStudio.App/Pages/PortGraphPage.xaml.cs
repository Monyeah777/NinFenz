using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class PortGraphPage : CancellablePage
{
    private readonly ServiceGraph _svc = ServiceGraph.Current;
    private readonly PortGraphService? _service;
    private readonly PortGraphUiActions? _actions;
    private readonly List<string> _candidateIds = new();
    private readonly List<string> _assetIds = new();

    public PortGraphPage()
    {
        InitializeComponent();
        _service = _svc.PortGraph;
        _actions = _service is null ? null : new PortGraphUiActions(_service);
        ApplyLabels();
        foreach (var bucket in new[] { "edit", "run", "export", "audit", "pack", "import", "evidence", "ccos", "trust" })
            BucketBox.Items.Add(bucket);
        BucketBox.SelectedIndex = 0;
        foreach (var action in new[] { "promote", "deprecate", "mark-stale", "refresh" })
            LifecycleActionBox.Items.Add(action);
        LifecycleActionBox.SelectedIndex = 0;
        foreach (var src in new[] { "iade", "reflow", "desktop" })
            ImportSourceBox.Items.Add(src);
        ImportSourceBox.SelectedIndex = 0;
        foreach (var status in new[] { "accepted", "canonical", "candidate", "deprecated", "rejected" })
            AssetFilterBox.Items.Add(status);
        AssetFilterBox.SelectedIndex = 0;
        AssetFilterBox.SelectionChanged += (_, _) => RefreshAssets();
        Refresh();
    }

    private void ApplyLabels()
    {
        ApplyLedgerLabels();
        ApplyPlanLabels();
        ApplyAssetLabels();
        ApplyA11yNames();
    }

    private void ApplyLedgerLabels()
    {
        RefreshButton.Content = UxText.Get("UxCode_PortGraph_Refresh");
        CandidatesHeader.Text = UxText.Get("UxCode_PortGraph_CandidatesBase");
        ReviewerBox.PlaceholderText = UxText.Get("UxCode_PortGraph_ReviewerPlaceholder");
        ConfirmCheck.Content = UxText.Get("UxCode_PortGraph_ConfirmWrite");
        AcceptButton.Content = UxText.Get("UxCode_PortGraph_Accept");
        RejectButton.Content = UxText.Get("UxCode_PortGraph_Reject");
        LifecycleHeader.Text = UxText.Get("UxCode_PortGraph_LifecycleHeader");
        AssetIdBox.PlaceholderText = UxText.Get("UxCode_PortGraph_AssetIdPlaceholder");
        LifecycleNoteBox.PlaceholderText = UxText.Get("UxCode_PortGraph_LifecycleNotePlaceholder");
        LifecycleButton.Content = UxText.Get("UxCode_PortGraph_LifecycleButton");
        ImportHeader.Text = UxText.Get("UxCode_PortGraph_ImportHeader");
        ImportRootBox.PlaceholderText = UxText.Get("UxCode_PortGraph_ImportRootPlaceholder");
        ImportButton.Content = UxText.Get("UxCode_PortGraph_ImportButton");
        AssetListHeader.Text = UxText.Get("UxCode_PortGraph_AssetListBase");
        ReenterHeader.Text = UxText.Get("UxCode_PortGraph_ReenterHeader");
        ProvenancePathBox.PlaceholderText = UxText.Get("UxCode_PortGraph_ProvenancePlaceholder");
        ContentLenBox.PlaceholderText = UxText.Get("UxCode_PortGraph_ContentLenPlaceholder");
        ContractBox.PlaceholderText = UxText.Get("UxCode_PortGraph_RouteContractPlaceholder");
        ReenterButton.Content = UxText.Get("UxCode_PortGraph_ReenterButton");
    }

    private void ApplyPlanLabels()
    {
        PlanButton.Content = UxText.Get("UxCode_PortGraph_PlanButton");
        OrderIdBox.PlaceholderText = UxText.Get("UxCode_PortGraph_OrderIdPlaceholder");
        ExecHeader.Text = UxText.Get("UxCode_PortGraph_ExecHeader");
        PlanPathBox.PlaceholderText = UxText.Get("UxCode_PortGraph_PlanPathPlaceholder");
        RequestsPathBox.PlaceholderText = UxText.Get("UxCode_PortGraph_RequestsPathPlaceholder");
        ExecConfirmCheck.Content = UxText.Get("UxCode_PortGraph_ExecConfirm");
        ExecButton.Content = UxText.Get("UxCode_PortGraph_ExecButton");
        ReadPlanButton.Content = UxText.Get("UxCode_PortGraph_ReadPlanButton");
        StalePlanButton.Content = UxText.Get("UxCode_PortGraph_StalePlanButton");
        RouteContractBox.PlaceholderText = UxText.Get("UxCode_PortGraph_RouteContractPlaceholder");
        RouteAvailableBox.PlaceholderText = UxText.Get("UxCode_PortGraph_RouteAvailablePlaceholder");
        RouteWriteCheck.Content = UxText.Get("UxCode_PortGraph_RouteWriteCheck");
        RouteButton.Content = UxText.Get("UxCode_PortGraph_RouteButton");
        TemplateButton.Content = UxText.Get("UxCode_PortGraph_TemplateButton");
        BatchButton.Content = UxText.Get("UxCode_PortGraph_BatchButton");
        ClosureHeader.Text = UxText.Get("UxCode_PortGraph_ClosureHeader");
        GoalBox.PlaceholderText = UxText.Get("UxCode_PortGraph_GoalPlaceholder");
        SeedsBox.PlaceholderText = UxText.Get("UxCode_PortGraph_SeedsPlaceholder");
        ClosureWriteCheck.Content = UxText.Get("UxCode_PortGraph_ClosureWriteCheck");
        ClosurePlanButton.Content = UxText.Get("UxCode_PortGraph_ClosurePlanButton");
        GraphCheckHeader.Text = UxText.Get("UxCode_PortGraph_GraphCheckHeader");
        GraphPathBox.PlaceholderText = UxText.Get("UxCode_PortGraph_GraphPathPlaceholder");
        GraphCheckButton.Content = UxText.Get("UxCode_PortGraph_GraphCheckButton");
        StaleDiffHeader.Text = UxText.Get("UxCode_PortGraph_StaleDiffHeader");
        PreviousCheckBox.PlaceholderText = UxText.Get("UxCode_PortGraph_PreviousCheckPlaceholder");
        CurrentCheckBox.PlaceholderText = UxText.Get("UxCode_PortGraph_CurrentCheckPlaceholder");
        StaleDiffButton.Content = UxText.Get("UxCode_PortGraph_StaleDiffButton");
        WatchHeader.Text = UxText.Get("UxCode_PortGraph_WatchHeader");
        WatchStateBox.PlaceholderText = UxText.Get("UxCode_PortGraph_WatchStatePlaceholder");
        WatchStatusButton.Content = UxText.Get("UxCode_PortGraph_WatchStatusButton");
    }

    private void ApplyAssetLabels()
    {
        TemplatePathBox.PlaceholderText = UxText.Get("UxCode_PortGraph_TemplatePathPlaceholder");
        BatchPathBox.PlaceholderText = UxText.Get("UxCode_PortGraph_BatchPathPlaceholder");
        OrdersDirBox.PlaceholderText = UxText.Get("UxCode_PortGraph_OrdersDirPlaceholder");
    }

    private void ApplyA11yNames()
    {
        AutomationProperties.SetName(OrderIdBox, UxText.Get("UxCode_PortGraph_OrderIdPlaceholder"));
        AutomationProperties.SetName(ReviewerBox, UxText.Get("UxCode_PortGraph_ReviewerPlaceholder"));
        AutomationProperties.SetName(PlanPathBox, UxText.Get("UxCode_PortGraph_PlanPathPlaceholder"));
        AutomationProperties.SetName(RequestsPathBox, UxText.Get("UxCode_PortGraph_RequestsPathPlaceholder"));
        AutomationProperties.SetName(AssetIdBox, UxText.Get("UxCode_PortGraph_AssetIdPlaceholder"));
        AutomationProperties.SetName(LifecycleNoteBox, UxText.Get("UxCode_PortGraph_LifecycleNotePlaceholder"));
        AutomationProperties.SetName(ImportRootBox, UxText.Get("UxCode_PortGraph_ImportRootPlaceholder"));
        AutomationProperties.SetName(RouteContractBox, UxText.Get("UxCode_PortGraph_RouteContractPlaceholder"));
        AutomationProperties.SetName(RouteAvailableBox, UxText.Get("UxCode_PortGraph_RouteAvailablePlaceholder"));
        AutomationProperties.SetName(TemplatePathBox, UxText.Get("UxCode_PortGraph_TemplatePathPlaceholder"));
        AutomationProperties.SetName(BatchPathBox, UxText.Get("UxCode_PortGraph_BatchPathPlaceholder"));
        AutomationProperties.SetName(OrdersDirBox, UxText.Get("UxCode_PortGraph_OrdersDirPlaceholder"));
        AutomationProperties.SetName(ProvenancePathBox, UxText.Get("UxCode_PortGraph_ProvenancePlaceholder"));
        AutomationProperties.SetName(ContentLenBox, UxText.Get("UxCode_PortGraph_ContentLenPlaceholder"));
        AutomationProperties.SetName(ContractBox, UxText.Get("UxCode_PortGraph_RouteContractPlaceholder"));
        AutomationProperties.SetName(BucketBox, UxText.Get("UxCode_PortGraph_A11yBucket"));
        AutomationProperties.SetName(LifecycleActionBox, UxText.Get("UxCode_PortGraph_A11yLifecycleAction"));
        AutomationProperties.SetName(ImportSourceBox, UxText.Get("UxCode_PortGraph_A11yImportSource"));
        AutomationProperties.SetName(AssetFilterBox, UxText.Get("UxCode_PortGraph_A11yAssetFilter"));
        AutomationProperties.SetName(CandidateList, UxText.Get("UxCode_PortGraph_A11yCandidateList"));
        AutomationProperties.SetName(AssetList, UxText.Get("UxCode_PortGraph_A11yAssetList"));
        AutomationProperties.SetName(GoalBox, UxText.Get("UxCode_PortGraph_GoalPlaceholder"));
        AutomationProperties.SetName(SeedsBox, UxText.Get("UxCode_PortGraph_SeedsPlaceholder"));
        AutomationProperties.SetName(GraphPathBox, UxText.Get("UxCode_PortGraph_GraphPathPlaceholder"));
        AutomationProperties.SetName(PreviousCheckBox, UxText.Get("UxCode_PortGraph_PreviousCheckPlaceholder"));
        AutomationProperties.SetName(CurrentCheckBox, UxText.Get("UxCode_PortGraph_CurrentCheckPlaceholder"));
        AutomationProperties.SetName(WatchStateBox, UxText.Get("UxCode_PortGraph_WatchStatePlaceholder"));
    }

    private static string Unavailable => UxText.Get("UxCode_PortGraph_ServiceUnavailable");
    private string PlanPath => (PlanPathBox.Text ?? "").Trim();
    private string RequestsPath => (RequestsPathBox.Text ?? "").Trim();

    private void OnRefreshClick(object sender, RoutedEventArgs e)
    {
        if (_svc.PortGraph is null) { StatusText.Text = Unavailable; return; }
        Refresh();
    }

    private void OnPlanClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { PlanText.Text = Unavailable; return; }
        PlanText.Text = _actions.OrderPlan((OrderIdBox.Text ?? "").Trim());
    }

    private void OnExecClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { ExecText.Text = Unavailable; return; }
        ExecText.Text = _actions.WritePlan((BucketBox.SelectedItem as string) ?? "", PlanPath, RequestsPath, ExecConfirmCheck.IsChecked == true);
    }

    private void OnReadPlanClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { ReadPlanText.Text = Unavailable; return; }
        ReadPlanText.Text = _actions.ReadPlan(PlanPath, RequestsPath);
    }

    private void OnStalePlanClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { StalePlanText.Text = Unavailable; return; }
        StalePlanText.Text = _actions.StalePlan(PlanPath);
    }

    private void OnLifecycleClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { LifecycleText.Text = Unavailable; return; }
        var id = (AssetIdBox.Text ?? "").Trim();
        var reviewer = (ReviewerBox.Text ?? "").Trim();
        var note = (LifecycleNoteBox.Text ?? "").Trim();
        var action = (LifecycleActionBox.SelectedItem as string) ?? "";
        LifecycleText.Text = _actions.Lifecycle(action, id, reviewer, note, ConfirmCheck.IsChecked == true);
        Refresh();
    }

    private void OnImportClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { ImportText.Text = Unavailable; return; }
        var source = (ImportSourceBox.SelectedItem as string) ?? "";
        var rootPath = (ImportRootBox.Text ?? "").Trim();
        ImportText.Text = _actions.ImportLegacy(source, rootPath, ConfirmCheck.IsChecked == true);
        Refresh();
    }

    private void OnReenterClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { ReenterText.Text = Unavailable; return; }
        var path = (ProvenancePathBox.Text ?? "").Trim();
        var contract = (ContractBox.Text ?? "").Trim();
        var contentLen = (ContentLenBox.Text ?? "").Trim();
        ReenterText.Text = _actions.Reenter(path, contentLen, contract, ConfirmCheck.IsChecked == true);
        Refresh();
    }

    private void OnBatchClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { BatchText.Text = Unavailable; return; }
        BatchText.Text = _actions.BatchPlan((BatchPathBox.Text ?? "").Trim(), (OrdersDirBox.Text ?? "").Trim());
    }

    private void OnTemplateClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { TemplateText.Text = Unavailable; return; }
        TemplateText.Text = _actions.TemplatePlan((TemplatePathBox.Text ?? "").Trim());
    }

    private void OnRouteClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { RouteText.Text = Unavailable; return; }
        RouteText.Text = _actions.Route((RouteContractBox.Text ?? "").Trim(), (RouteAvailableBox.Text ?? "").Trim(), RouteWriteCheck.IsChecked == true);
    }

    private void OnClosurePlanClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { ClosurePlanText.Text = Unavailable; return; }
        ClosurePlanText.Text = _actions.ClosurePlan((GoalBox.Text ?? "").Trim(), (SeedsBox.Text ?? "").Trim(), ClosureWriteCheck.IsChecked == true);
    }

    private void OnGraphCheckClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { GraphCheckText.Text = Unavailable; return; }
        GraphCheckText.Text = _actions.GraphCheck((GraphPathBox.Text ?? "").Trim());
    }

    private void OnStaleDiffClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { StaleDiffText.Text = Unavailable; return; }
        StaleDiffText.Text = _actions.StaleDiff((PreviousCheckBox.Text ?? "").Trim(), (CurrentCheckBox.Text ?? "").Trim());
    }

    private void OnWatchStatusClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { WatchText.Text = Unavailable; return; }
        WatchText.Text = _actions.WatchStatus((WatchStateBox.Text ?? "").Trim());
    }

    private void Refresh()
    {
        if (_actions is null) { StatusText.Text = Unavailable; return; }
        StatusText.Text = _actions.RefreshStatus();
        RefreshCandidates();
        RefreshAssets();
    }

    private void RefreshCandidates()
    {
        if (_actions is null) return;
        var list = _actions.Candidates();
        CandidatesHeader.Text = list.Header;
        _candidateIds.Clear();
        CandidateList.Items.Clear();
        foreach (var id in list.Ids) _candidateIds.Add(id);
        foreach (var item in list.Items) CandidateList.Items.Add(item);
    }

    private void RefreshAssets()
    {
        if (_actions is null) return;
        var status = (AssetFilterBox.SelectedItem as string) ?? "";
        var list = _actions.Assets(status);
        AssetListHeader.Text = list.Header;
        _assetIds.Clear();
        AssetList.Items.Clear();
        foreach (var id in list.Ids) _assetIds.Add(id);
        foreach (var item in list.Items) AssetList.Items.Add(item);
    }

    private void OnAssetSelected(object sender, SelectionChangedEventArgs e)
    {
        var index = AssetList.SelectedIndex;
        if (index >= 0 && index < _assetIds.Count)
            AssetIdBox.Text = _assetIds[index];
    }

    private void OnAcceptClick(object sender, RoutedEventArgs e) => ReviewSelected("accept");

    private void OnRejectClick(object sender, RoutedEventArgs e) => ReviewSelected("reject");

    private void ReviewSelected(string decision)
    {
        if (_actions is null) { ReviewText.Text = Unavailable; return; }
        var index = CandidateList.SelectedIndex;
        var candidateId = index >= 0 && index < _candidateIds.Count ? _candidateIds[index] : null;
        var reviewer = (ReviewerBox.Text ?? "").Trim();
        ReviewText.Text = _actions.Review(candidateId, decision, reviewer, ConfirmCheck.IsChecked == true);
        Refresh();
    }
}
