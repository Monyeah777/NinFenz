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
        BindConfirmationTargets();
        Refresh();
    }

    private void BindConfirmationTargets()
    {
        foreach (var box in new[] { PlanPathBox, RequestsPathBox })
            box.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => ExecConfirmCheck.IsChecked = false);
        BucketBox.SelectionChanged += (_, _) => ExecConfirmCheck.IsChecked = false;
        foreach (var box in new[] { ReviewerBox, AssetIdBox, LifecycleNoteBox, ImportRootBox,
            ProvenancePathBox, ContractBox, ContentLenBox })
            box.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => ConfirmCheck.IsChecked = false);
        CandidateList.SelectionChanged += (_, _) => ConfirmCheck.IsChecked = false;
        LifecycleActionBox.SelectionChanged += (_, _) => ConfirmCheck.IsChecked = false;
        ImportSourceBox.SelectionChanged += (_, _) => ConfirmCheck.IsChecked = false;
    }

    private bool TakeConfirmation()
    {
        var confirmed = ConfirmCheck.IsChecked == true;
        ConfirmCheck.IsChecked = false;
        return confirmed;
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
        var id = OrderIdBox.Text.Trim();
        _ = RunActionAsync(PlanText, () => _actions.OrderPlan(id));
    }

    private void OnExecClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { ExecText.Text = Unavailable; return; }
        var confirmed = ExecConfirmCheck.IsChecked == true;
        ExecConfirmCheck.IsChecked = false;
        var bucket = BucketBox.SelectedItem as string ?? "";
        var plan = PlanPath;
        var requests = RequestsPath;
        _ = RunActionAsync(ExecText, () => _actions.WritePlan(bucket, plan, requests, confirmed), write: true);
    }

    private void OnReadPlanClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { ReadPlanText.Text = Unavailable; return; }
        var plan = PlanPath;
        var requests = RequestsPath;
        _ = RunActionAsync(ReadPlanText, () => _actions.ReadPlan(plan, requests));
    }

    private void OnStalePlanClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { StalePlanText.Text = Unavailable; return; }
        var plan = PlanPath;
        _ = RunActionAsync(StalePlanText, () => _actions.StalePlan(plan));
    }

    private void OnLifecycleClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { LifecycleText.Text = Unavailable; return; }
        var id = (AssetIdBox.Text ?? "").Trim();
        var reviewer = (ReviewerBox.Text ?? "").Trim();
        var note = (LifecycleNoteBox.Text ?? "").Trim();
        var action = (LifecycleActionBox.SelectedItem as string) ?? "";
        var confirmed = TakeConfirmation();
        _ = RunActionAsync(LifecycleText, () => _actions.Lifecycle(action, id, reviewer, note, confirmed), write: true);
    }

    private void OnImportClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { ImportText.Text = Unavailable; return; }
        var source = (ImportSourceBox.SelectedItem as string) ?? "";
        var rootPath = (ImportRootBox.Text ?? "").Trim();
        var confirmed = TakeConfirmation();
        _ = RunActionAsync(ImportText, () => _actions.ImportLegacy(source, rootPath, confirmed), write: true);
    }

    private void OnReenterClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { ReenterText.Text = Unavailable; return; }
        var path = (ProvenancePathBox.Text ?? "").Trim();
        var contract = (ContractBox.Text ?? "").Trim();
        var contentLen = (ContentLenBox.Text ?? "").Trim();
        var confirmed = TakeConfirmation();
        _ = RunActionAsync(ReenterText, () => _actions.Reenter(path, contentLen, contract, confirmed), write: true);
    }

    private void OnBatchClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { BatchText.Text = Unavailable; return; }
        var batch = BatchPathBox.Text.Trim();
        var orders = OrdersDirBox.Text.Trim();
        _ = RunActionAsync(BatchText, () => _actions.BatchPlan(batch, orders));
    }

    private void OnTemplateClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { TemplateText.Text = Unavailable; return; }
        var template = TemplatePathBox.Text.Trim();
        _ = RunActionAsync(TemplateText, () => _actions.TemplatePlan(template));
    }

    private void OnRouteClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { RouteText.Text = Unavailable; return; }
        var contract = RouteContractBox.Text.Trim();
        var available = RouteAvailableBox.Text.Trim();
        var allowWrite = RouteWriteCheck.IsChecked == true;
        _ = RunActionAsync(RouteText, () => _actions.Route(contract, available, allowWrite));
    }

    private void OnClosurePlanClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { ClosurePlanText.Text = Unavailable; return; }
        var goal = GoalBox.Text.Trim();
        var seeds = SeedsBox.Text.Trim();
        var allowWrite = ClosureWriteCheck.IsChecked == true;
        _ = RunActionAsync(ClosurePlanText, () => _actions.ClosurePlan(goal, seeds, allowWrite));
    }

    private void OnGraphCheckClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { GraphCheckText.Text = Unavailable; return; }
        var path = GraphPathBox.Text.Trim();
        _ = RunActionAsync(GraphCheckText, () => _actions.GraphCheck(path));
    }

    private void OnStaleDiffClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { StaleDiffText.Text = Unavailable; return; }
        var previous = PreviousCheckBox.Text.Trim();
        var current = CurrentCheckBox.Text.Trim();
        _ = RunActionAsync(StaleDiffText, () => _actions.StaleDiff(previous, current));
    }

    private void OnWatchStatusClick(object sender, RoutedEventArgs e)
    {
        if (_actions is null) { WatchText.Text = Unavailable; return; }
        var path = WatchStateBox.Text.Trim();
        _ = RunActionAsync(WatchText, () => _actions.WatchStatus(path));
    }

    private long _ledgerVersion;
    private long _assetsVersion;
    private void Refresh() => _ = RefreshLedgerAsync(false);
    private void RefreshAssets() => _ = RefreshLedgerAsync(true);

    private async Task RefreshLedgerAsync(bool assetsOnly)
    {
        if (_actions is null) { StatusText.Text = Unavailable; return; }
        var lease = PageOps.Begin();
        var filter = AssetFilterBox.SelectedItem as string ?? "";
        var assetsVersion = ++_assetsVersion;
        var ledgerVersion = assetsOnly ? _ledgerVersion : ++_ledgerVersion;
        try
        {
            await PageOps.RunAsync(lease, ct => BackgroundWork.Run(() =>
                (Status: assetsOnly ? null : _actions.RefreshStatus(),
                 Candidates: assetsOnly ? null : _actions.Candidates(),
                 Assets: _actions.Assets(filter)), ct), snapshot =>
            {
                if (ledgerVersion == _ledgerVersion && snapshot.Candidates is { } candidates)
                {
                    StatusText.Text = snapshot.Status;
                    RefreshCandidates(candidates);
                }
                if (assetsVersion == _assetsVersion) DisplayAssets(snapshot.Assets);
            });
        }
        catch (Exception ex)
        {
            if (PageOps.IsCurrent(lease) && assetsVersion == _assetsVersion) App.ReportUiException(ex, "PortGraph.Refresh");
        }
    }

    private void RefreshCandidates(PortGraphUiList list)
    {
        CandidatesHeader.Text = list.Header;
        _candidateIds.Clear();
        CandidateList.Items.Clear();
        foreach (var id in list.Ids) _candidateIds.Add(id);
        foreach (var item in list.Items) CandidateList.Items.Add(item);
    }

    private void DisplayAssets(PortGraphUiList list)
    {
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
        var confirmed = TakeConfirmation();
        _ = RunActionAsync(ReviewText, () => _actions.Review(candidateId, decision, reviewer, confirmed), write: true);
    }

    private bool _writing;
    private readonly HashSet<TextBlock> _active = new();

    private async Task RunActionAsync(TextBlock target, Func<string> operation, bool write = false)
    {
        if (write && _writing) { StatusText.Text = UxText.Get("UxCode_Polish_Busy"); return; }
        if (!_active.Add(target)) return;
        var lease = PageOps.Begin();
        if (write) _writing = true;
        try
        {
            target.Text = "";
            await PageOps.RunAsync(lease, ct => BackgroundWork.Run(operation, ct), text =>
            {
                target.Text = text;
                if (write) Refresh();
            });
        }
        catch (Exception ex)
        {
            if (!PageOps.IsCurrent(lease)) return;
            target.Text = SecurityService.RedactText(ex.Message);
            App.ReportUiException(ex, "PortGraph.Action");
        }
        finally
        {
            _active.Remove(target);
            if (write) _writing = false;
        }
    }
}
