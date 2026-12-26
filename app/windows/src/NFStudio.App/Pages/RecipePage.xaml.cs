using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Recipe;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

public sealed partial class RecipePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly RecipeStore _store = new();
    private List<RecipeSummary> _items = new();

    public RecipePage()
    {
        InitializeComponent();
        RootText.Text = _store.Root;
        var recipes = _store.List();
        _items = recipes.ToList();
        foreach (var recipe in recipes) RecipeList.Items.Add(recipe.Title + " · " + recipe.Version + " · " + recipe.Id);
        StatusText.Text = recipes.Count == 0 ? UxText.Get("UxCode_Recipe_NoRecipes") : recipes.Count + UxText.Get("UxCode_Recipe_RecipeCountSuffix");
        if (recipes.Count == 0) ShowRecipeListEmpty(UxText.Get("UxCode_Recipe_NoRecipes"));
    }

    private static string InputLine(RecipeCardInputView io) =>
        io.Slot + " " + io.Name + " required=" + io.RequiredRaw + " " + io.Kind + " from=" + io.From
        + (io.HasExample ? " example=yes" : " example=unknown");

    private static string OutputLine(RecipeCardOutputView oo) =>
        oo.Label + " / " + oo.Form + " from=" + oo.From;

    private static string ConstraintLine(RecipeCardConstraintView co) =>
        co.Text + " [" + co.Source + "]";

    private static string GateLine(RecipeCardGateView go) =>
        "step=" + go.Step + " block_on=" + go.BlockOn + " prompt=" + go.Prompt;

    private static string GapLine(RecipeCardGapView go) =>
        go.Code + " " + go.Message + " · fix: " + go.Fix;

    private static string ExampleText(RecipeCardExampleView ex) =>
        "example: " + ex.Name + " · last_result=" + ex.LastResult
        + " · expected=" + ex.ExpectedOutputDigest + " · run_ref=" + ex.RunRef;

    private static string CostText(RecipeCardCostView cost) =>
        "cost_hint: " + cost.Basis + " · " + cost.Note;

    private static string SignalsText(RecipeCardSignalsView sg) =>
        "signals(" + sg.Window + "): runs=" + sg.RunsRaw
        + " · p50_ms=" + sg.P50MsRaw + " · p95_ms=" + sg.P95MsRaw
        + " · errors.rate_ppm=" + sg.RatePpmRaw + " · saturation=" + sg.SaturationBasisRaw
        + " · as_of=" + sg.AsOf;

    private void OnRecipeSelectionChanged(object sender, SelectionChangedEventArgs e) => LoadCard();

    private void OnLoadCard(object sender, RoutedEventArgs e) => LoadCard();

    private void LoadCard()
    {
        var idx = RecipeList.SelectedIndex;
        if (idx < 0 || idx >= _items.Count)
        {
            RecipeCardStatusText.Text = UxText.Get("UxCode_Recipe_SelectRecipeFirst");
            RecipeStartButton.IsEnabled = false;
            return;
        }
        var svc = _svc.RecipeCards;
        if (svc is null) { RecipeCardStatusText.Text = UxText.Get("UxCode_Recipe_CoreNotReadyCardsUnavailable"); RecipeStartButton.IsEnabled = false; return; }
        var call = new RecipeCardPageViewModel(svc).CardForRecipe(_items[idx].Id);
        var res = call.Response;
        if (!res.Ok)
        {
            RecipeCardStatusText.Text = UxText.Get("UxCode_Recipe_CardReadFailedPrefix") + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · " + (res.Error?.Fix ?? "");
            RecipeStartButton.IsEnabled = false;
            return;
        }
        var c = call.Value;
        var status = c.Status;
        RecipeCardStatusText.Text = "status=" + status + " · runnable=" + (c.RunnableText == "true" ? "true" : "false");
        RecipeCardTitleText.Text = c.Title + " · v" + c.RecipeVersion + " · form=" + c.Form;
        RecipeCardPurposeText.Text = UxText.Get("UxCode_Recipe_PurposePrefix") + c.Purpose + UxText.Get("UxCode_Recipe_OpenParenFullwidth") + c.PurposeFrom + UxText.Get("UxCode_Recipe_CloseParenFullwidth");
        RecipeCardDigestText.Text = "card_id=" + c.CardId + " · card_digest=" + c.CardDigest + " · source_digest=" + c.SourceDigest;
        var ins = c.Inputs.Select(InputLine).ToList();
        RecipeCardInputsText.Text = "inputs(" + ins.Count + "): " + string.Join(" | ", ins);
        var outs = c.Outputs.Select(OutputLine).ToList();
        RecipeCardOutputsText.Text = "outputs(" + outs.Count + "): " + string.Join(" | ", outs);
        var cons = c.Constraints.Select(ConstraintLine).ToList();
        RecipeCardConstraintsText.Text = "constraints(" + cons.Count + "): " + string.Join(" | ", cons);
        var gates = c.Gates.Select(GateLine).ToList();
        RecipeCardGatesText.Text = "gates(" + gates.Count + "): " + string.Join(" | ", gates);
        RecipeCardExampleText.Text = ExampleText(c.Example);
        RecipeCardCostText.Text = CostText(c.Cost);
        RecipeCardSignalsText.Text = SignalsText(c.Signals);
        var gaps = c.Gaps.Select(GapLine).ToList();
        RecipeCardGapsText.Text = "gaps(" + gaps.Count + "): " + string.Join(" | ", gaps);
        RecipeStartButton.IsEnabled = status == "ready";
        if (status == "ready") RecipeStartStatusText.Text = UxText.Get("UxCode_Recipe_CardRunnableHint");
    }

    private void OnInduce(object sender, RoutedEventArgs e) => Frame.Navigate(typeof(InductionPage), ServiceGraph.Current);

    private void OnRecord(object sender, RoutedEventArgs e) => Frame.Navigate(typeof(RecordingPage), ServiceGraph.Current);

    private void OnWhoUses(object sender, RoutedEventArgs e)
    {
        var idx = RecipeList.SelectedIndex;
        var id = idx >= 0 && idx < _items.Count ? _items[idx].Id : "";
        Frame.Navigate(typeof(ReferenceImpactPage), id.Length > 0 ? "recipe:" + id : "");
    }

    private void OnRecipeStart(object sender, RoutedEventArgs e)
    {
        var idx = RecipeList.SelectedIndex;
        if (idx < 0 || idx >= _items.Count) { RecipeStartStatusText.Text = UxText.Get("UxCode_Recipe_SelectRecipeFirst"); return; }
        var svc = _svc.RecipeCards;
        if (svc is null) { RecipeStartStatusText.Text = UxText.Get("UxCode_Recipe_CoreNotReady"); return; }
        var call = new RecipeCardPageViewModel(svc).StartDraft(_items[idx].Id);
        var res = call.Response;
        if (!res.Ok)
        {
            RecipeStartStatusText.Text = UxText.Get("UxCode_Recipe_CreateDraftFailedPrefix") + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · " + (res.Error?.Fix ?? "");
            return;
        }
        var path = call.Value.Path;
        RecipeStartStatusText.Text = UxText.Get("UxCode_Recipe_DraftOrderCreatedPrefix") + path;
        if (path.Length > 0) Frame.Navigate(typeof(OrderDetailPage), path);
    }

    // ---------------- V6-18 做法升级与迁移（diff / 受影响旧单 / 预览 / 迁移 / 继续旧版 / 回滚）
    private readonly List<RecipeUpgradeItemView> _upgradeItems = new();
    private readonly List<RecipeAffectedOrderView> _affectedItems = new();
    private readonly List<RecipeMigrationView> _migrationItems = new();
    private string _upgradeRecipeId = "";
    private string _upgradeFromDigest = "";
    private string _upgradeToDigest = "";
    private string _selectedMigrationId = "";

    private static string ErrText(CoreResponse res) =>
        (res.Error?.Code ?? "NF-E-005") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? "");

    private static string ShortDigest(string v) => v.Length > 16 ? v[..16] + "…" : v;

    private void OnUpgradeRefresh(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeStatusText.Text = UxText.Get("UxCode_Recipe_CoreNotReadyColon") + (_svc.Error ?? ""); return; }
        var call = new RecipeUpgradePageViewModel(svc).Upgrades(null);
        var res = call.Response;
        if (!res.Ok) { UpgradeStatusText.Text = UxText.Get("UxCode_Recipe_ScanUpgradeCandidatesFailedPrefix") + ErrText(res); return; }
        var r = call.Value;
        UpgradeList.Items.Clear(); AffectedOrdersList.Items.Clear();
        _upgradeItems.Clear(); _affectedItems.Clear();
        foreach (var it in r.Items)
        {
            _upgradeItems.Add(it);
            var sameVer = it.SameVersionDiffDigest;
            var tag = sameVer ? UxText.Get("UxCode_Recipe_SameVersionDiffDigestTag") : it.SemverRelation;
            UpgradeList.Items.Add(it.RecipeId + " · " + it.From.Version + " → " + it.To.Version
                + " · [" + tag + "] · breaking=" + it.BreakingRaw + UxText.Get("UxCode_Recipe_AffectedCountPrefix") + it.AffectedCountRaw);
            foreach (var ao in it.Affected)
            {
                _affectedItems.Add(ao);
                AffectedOrdersList.Items.Add(ao.OrderId + "@r" + ao.RevisionRaw + " · state=" + ao.State
                    + " · is_current=" + ao.IsCurrentRaw + " · " + it.RecipeId + " "
                    + it.From.Version + " → " + it.To.Version);
            }
        }
        UpgradeStatusText.Text = UxText.Get("UxCode_Recipe_ScanCompletePrefix") + r.ItemsCount + UxText.Get("UxCode_Recipe_CandidateCountAffectedRevisionsPrefix")
            + _affectedItems.Count + UxText.Get("UxCode_Recipe_ScanNoAutoUpgradeHint");
        UpgradeLinksText.Text = UxText.Get("UxCode_Recipe_RelatedLinksHint");
    }

    private void OnUpgradeSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = UpgradeList.SelectedIndex;
        if (i < 0 || i >= _upgradeItems.Count) return;
        var it = _upgradeItems[i];
        _upgradeRecipeId = it.RecipeId;
        _upgradeFromDigest = it.From.Digest;
        _upgradeToDigest = it.To.Digest;
        UpgradeStatusText.Text = UxText.Get("UxCode_Recipe_SelectedUpgradeCandidatePrefix") + _upgradeRecipeId + " " + it.From.Version + " → " + it.To.Version
            + UxText.Get("UxCode_Recipe_CompareDiffBreakingHint") + ShortDigest(_upgradeFromDigest) + " → " + ShortDigest(_upgradeToDigest);
        UpgradeLinksText.Text = UxText.Get("UxCode_Recipe_V607AddressPrefix") + _upgradeRecipeId + "@" + it.To.Version
            + UxText.Get("UxCode_Recipe_V608RecipeCardRunLockHint");
    }

    private void OnAffectedOrderSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = AffectedOrdersList.SelectedIndex;
        if (i < 0 || i >= _affectedItems.Count) return;
        var a = _affectedItems[i];
        UpgradeOrderIdBox.Text = a.OrderId;
        UpgradeRevisionBox.Text = "";
        UpgradeStatusText.Text = UxText.Get("UxCode_Recipe_SelectedAffectedOldOrderPrefix") + a.OrderId + "@r" + a.RevisionRaw + UxText.Get("UxCode_Recipe_OpenParenState") + a.State
            + UxText.Get("UxCode_Recipe_CommaIsCurrent") + a.IsCurrentRaw + UxText.Get("UxCode_Recipe_AffectedOrderPreviewHint");
    }

    private void OnUpgradeDiff(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeStatusText.Text = UxText.Get("UxCode_Recipe_CoreNotReady"); return; }
        if (UpgradeList.SelectedIndex < 0) { UpgradeStatusText.Text = UxText.Get("UxCode_Recipe_ClickScanUpgradeCandidates"); return; }
        var call = new RecipeUpgradePageViewModel(svc).Diff(_upgradeRecipeId, _upgradeFromDigest, _upgradeToDigest);
        var res = call.Response;
        if (!res.Ok) { UpgradeStatusText.Text = UxText.Get("UxCode_Recipe_DiffFailedPrefix") + ErrText(res); return; }
        var d = call.Value;
        var sev = d.Severity;
        UpgradeDiffSummaryText.Text = UxText.Get("UxCode_Recipe_DiffReadOnlyPrefix") + d.From.Id + " " + d.From.Version + " → " + d.To.Version
            + " · same=" + d.SameRaw + " · same_version_diff_digest=" + d.SameVersionDiffDigestRaw
            + " · breaking=" + sev.BreakingRaw + " · compatible=" + sev.CompatibleRaw
            + " · reasons=" + sev.ReasonsRaw + "\nfrom.digest=" + d.FromDigest + "\nto.digest=" + d.ToDigest
            + "\ndiff_digest=" + d.DiffDigest;
        UpgradeDiffList.Items.Clear();
        ResetUpgradeDiffEmpty();
        foreach (var ch in d.Changes)
        {
            var breaking = ch.Breaking;
            var mark = breaking ? "⚠ BREAKING" : "✓ ok";
            UpgradeDiffList.Items.Add("[" + ch.Kind + "] " + mark + " · " + ch.Path + " · reason=" + ch.Reason
                + "\n  old=" + ch.OldRaw + "\n  new=" + ch.NewRaw);
        }
        if (d.ChangesCount == 0) ShowUpgradeDiffEmpty(d.SameRaw); else ResetUpgradeDiffEmpty();
        UpgradeStatusText.Text = UxText.Get("UxCode_Recipe_DiffCompletePrefix") + d.ChangesCount + UxText.Get("UxCode_Recipe_ChangesBreakingHintSuffix");
    }

    private void OnUpgradePreview(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradePreviewStatusText.Text = UxText.Get("UxCode_Recipe_CoreNotReady"); return; }
        var orderId = (UpgradeOrderIdBox.Text ?? "").Trim();
        if (orderId.Length == 0) { UpgradePreviewStatusText.Text = UxText.Get("UxCode_Recipe_SelectAffectedOrderFirst"); return; }
        if (_upgradeToDigest.Length == 0) { UpgradePreviewStatusText.Text = UxText.Get("UxCode_Recipe_ClickScanAndSelectCandidate"); return; }
        int? rev = int.TryParse((UpgradeRevisionBox.Text ?? "").Trim(), out var rr) ? rr : null;
        var call = new RecipeUpgradePageViewModel(svc).Preview(_upgradeRecipeId, _upgradeToDigest, orderId,
            UpgradeParametersBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text, rev);
        if (call.MissingRecipe) { UpgradePreviewStatusText.Text = UxText.Get("UxCode_Recipe_TargetNewRecipeMissingRegister"); return; }
        var res = call.Response;
        if (!res.Ok)
        {
            UpgradePreviewStatusText.Text = UxText.Get("UxCode_Recipe_PreviewFailedPrefix") + ErrText(res);
            UpgradePreviewDigestText.Text = ""; UpgradePreviewIssuesList.Items.Clear();
            ResetPreviewIssuesState();
            return;
        }
        var rec = call.Value;
        var pv = rec.Preview;
        UpgradePreviewStatusText.Text = UxText.Get("UxCode_Recipe_PreviewReadOnlyImpactPrefix") + pv.Impact + " · can_build=" + pv.CanBuild
            + " · dry_run_verdict=" + pv.DryRunVerdictRaw + " · parameters_source=" + pv.ParametersSource
            + "\nparameters=" + pv.ParametersRaw + "\n  effective=" + pv.EffectiveParametersRaw + " · defaulted=" + pv.DefaultedRaw
            + "\norder_ref=" + rec.OrderRef.OrderId + "@r" + rec.OrderRef.RevisionRaw
            + " · from=" + rec.FromVersion + " → to=" + rec.ToVersion;
        UpgradePreviewDigestText.Text = UxText.Get("UxCode_Recipe_PreviewMigrationDigestPrefix") + rec.MigrationDigest
            + " · diff_digest=" + rec.DiffDigest + " · id=" + rec.Id;
        UpgradeExpectedDigestBox.Text = rec.MigrationDigest;
        UpgradePreviewIssuesList.Items.Clear();
        ResetPreviewIssuesState();
        foreach (var i in pv.ParamIssues)
            UpgradePreviewIssuesList.Items.Add("param_issue " + i.Code + " · " + i.Path + " · " + i.Message + " · fix: " + i.Fix);
        foreach (var b in pv.Blockers)
            UpgradePreviewIssuesList.Items.Add("blocker " + b.Code + " · " + b.Path + " · " + b.Message + " · fix: " + b.Fix);
        if (UpgradePreviewIssuesList.Items.Count == 0)
            ShowPreviewIssuesEmpty(UxText.Get("UxCode_Recipe_NoParamIssuesPrefix") + pv.CanBuild + UxText.Get("UxCode_Recipe_CanBuildUnknownSuffix"));
        UpgradeStatusText.Text = UxText.Get("UxCode_Recipe_PreviewCompleteImpactPrefix") + pv.Impact + UxText.Get("UxCode_Recipe_PreviewConfirmApplyHint");
    }

    private bool GateUpgradeWrite(out string expected)
    {
        expected = (UpgradeExpectedDigestBox.Text ?? "").Trim();
        if (UpgradeConfirmCheck.IsChecked != true) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_WriteRefusedConfirm"); return false; }
        if ((UpgradeReasonBox.Text ?? "").Trim().Length == 0) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_WriteRefusedReason"); return false; }
        if (expected.Length == 0) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_WriteRefusedPreviewFirst"); return false; }
        return true;
    }

    private void OnUpgradeApply(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_CoreNotReady"); return; }
        if (!GateUpgradeWrite(out var expected)) return;
        var orderId = (UpgradeOrderIdBox.Text ?? "").Trim();
        int? rev = int.TryParse((UpgradeRevisionBox.Text ?? "").Trim(), out var rr) ? rr : null;
        var call = new RecipeUpgradePageViewModel(svc).Apply(_upgradeRecipeId, _upgradeToDigest, orderId, expected,
            UpgradeReasonBox.Text, UpgradeParametersBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text, rev);
        if (call.MissingRecipe) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_TargetNewRecipeMissingScanRegister"); return; }
        var res = call.Response;
        if (!res.Ok) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_MigrationRejectedPrefix") + ErrText(res); return; }
        var rec = call.Value;
        var nr = rec.Applied.NewOrderRef;
        var ver = rec.Applied.Verification;
        UpgradeResultText.Text = UxText.Get("UxCode_Recipe_ExplicitMigratedPrefix") + rec.State + UxText.Get("UxCode_Recipe_RecordPrefix") + rec.Id + UxText.Get("UxCode_Recipe_NewRevisionPrefix") + nr.RevisionRaw
            + UxText.Get("UxCode_Recipe_OldRevisionSnapshotSuffix") + ShortDigest(rec.Applied.ReleaseDigest)
            + " · migration_digest=" + rec.MigrationDigest
            + UxText.Get("UxCode_Recipe_PostMigrationVerifyPrefix") + ver.ParamOkRaw + " · can_build=" + ver.CanBuild + " · dry_run_verdict=" + ver.DryRunVerdictRaw
            + UxText.Get("UxCode_Recipe_RollbackAvailableHint");
        OnUpgradeList(sender, e);
    }

    private void OnUpgradeStay(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_CoreNotReady"); return; }
        if (!GateUpgradeWrite(out var expected)) return;
        var orderId = (UpgradeOrderIdBox.Text ?? "").Trim();
        int? rev = int.TryParse((UpgradeRevisionBox.Text ?? "").Trim(), out var rr) ? rr : null;
        var call = new RecipeUpgradePageViewModel(svc).Stay(_upgradeRecipeId, _upgradeToDigest, orderId, expected,
            UpgradeReasonBox.Text, UpgradeParametersBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text, rev);
        if (call.MissingRecipe) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_TargetNewRecipeMissingCandidate"); return; }
        var res = call.Response;
        if (!res.Ok) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_StayRejectedPrefix") + ErrText(res); return; }
        var rec = call.Value;
        UpgradeResultText.Text = UxText.Get("UxCode_Recipe_ExplicitStayPrefix") + rec.State + " · decision.kind=" + rec.Decision.Kind
            + UxText.Get("UxCode_Recipe_RecordPrefix") + rec.Id + UxText.Get("UxCode_Recipe_StayNoChangeSuffix") + rec.MigrationDigest;
        OnUpgradeList(sender, e);
    }

    private void OnUpgradeList(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeVerifyText.Text = UxText.Get("UxCode_Recipe_CoreNotReady"); return; }
        var call = new RecipeUpgradePageViewModel(svc).List(null);
        var res = call.Response;
        if (!res.Ok) { UpgradeVerifyText.Text = UxText.Get("UxCode_Recipe_ReadMigrationRecordsFailedPrefix") + ErrText(res); return; }
        var r = call.Value;
        UpgradeMigrationList.Items.Clear(); _migrationItems.Clear();
        ResetUpgradeMigrationEmpty();
        foreach (var m in r.Items)
        {
            _migrationItems.Add(m);
            var dec = m.Decision;
            UpgradeMigrationList.Items.Add(m.Id + " · state=" + m.State + " · kind=" + dec.Kind
                + " · " + m.OrderRef.OrderId + "@r" + m.OrderRef.RevisionRaw
                + " → new_rev=" + m.Applied.NewOrderRef.RevisionRaw
                + " · rollback_of=" + m.RollbackOf + " · rolled_back_by=" + m.RolledBackBy
                + " · reason=" + dec.Reason);
        }
        foreach (var bad in r.Invalid)
            UpgradeMigrationList.Items.Add(UxText.Get("UxCode_Recipe_InvalidRecordPrefix") + bad.File + " · " + bad.Code + " · " + bad.Message);
        if (UpgradeMigrationList.Items.Count == 0) ShowUpgradeMigrationEmpty(); else ResetUpgradeMigrationEmpty();
        UpgradeVerifyText.Text = UxText.Get("UxCode_Recipe_MigrationRecordsReadOnlyPrefix") + r.TotalRaw + " · invalid=" + r.InvalidCount
            + UxText.Get("UxCode_Recipe_MigrationRecordsHint");
    }

    private void OnUpgradeMigrationSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = UpgradeMigrationList.SelectedIndex;
        if (i < 0 || i >= _migrationItems.Count) return;
        var m = _migrationItems[i];
        _selectedMigrationId = m.Id;
        var dec = m.Decision;
        UpgradeVerifyText.Text = UxText.Get("UxCode_Recipe_SelectedMigrationRecordPrefix") + _selectedMigrationId + " · state=" + m.State + " · kind=" + dec.Kind
            + " · by=" + dec.By + " · at=" + dec.At + " · reason=" + dec.Reason
            + "\nfrom=" + m.FromVersion + " → to=" + m.ToVersion + " · diff_digest=" + m.DiffDigest
            + " · migration_digest=" + m.MigrationDigest;
    }

    private void OnUpgradeVerify(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeVerifyText.Text = UxText.Get("UxCode_Recipe_CoreNotReady"); return; }
        if (_selectedMigrationId.Length == 0) { UpgradeVerifyText.Text = UxText.Get("UxCode_Recipe_SelectMigrationRecordFirst"); return; }
        var call = new RecipeUpgradePageViewModel(svc).Verify(_selectedMigrationId);
        var res = call.Response;
        if (!res.Ok) { UpgradeVerifyText.Text = UxText.Get("UxCode_Recipe_VerifyFailedPrefix") + ErrText(res); return; }
        var r = call.Value;
        var lines = new List<string> {
            UxText.Get("UxCode_Recipe_VerifyReadOnlyPrefix") + _selectedMigrationId + " · ok=" + r.OkRaw + " · verdict=" + r.Verdict
                + " · state=" + r.State + " · digest_match=" + r.DigestMatchRaw,
            "checks=" + r.ChecksRaw,
        };
        foreach (var it in r.Issues)
            lines.Add("issue " + it.Code + " · " + it.Path + " · " + it.Message + " · fix: " + it.Fix);
        UpgradeVerifyText.Text = string.Join("\n", lines);
    }

    private void OnUpgradeRollbackPreview(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradePreviewStatusText.Text = UxText.Get("UxCode_Recipe_CoreNotReady"); return; }
        if (_selectedMigrationId.Length == 0) { UpgradePreviewStatusText.Text = UxText.Get("UxCode_Recipe_SelectAppliedMigrationRecordFirst"); return; }
        var call = new RecipeUpgradePageViewModel(svc).RollbackPreview(_selectedMigrationId, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text);
        var res = call.Response;
        if (!res.Ok) { UpgradePreviewStatusText.Text = UxText.Get("UxCode_Recipe_RollbackPreviewRejectedPrefix") + ErrText(res); return; }
        var rec = call.Value;
        var pv = rec.Preview;
        UpgradePreviewStatusText.Text = UxText.Get("UxCode_Recipe_RollbackPreviewReadOnlyPrefix") + rec.RollbackOf + " · impact=" + pv.Impact
            + " · can_build=" + pv.CanBuild + " · from=" + rec.FromVersion + " → to=" + rec.ToVersion;
        UpgradePreviewDigestText.Text = UxText.Get("UxCode_Recipe_RollbackPreviewMigrationDigestPrefix") + rec.MigrationDigest
            + " · diff_digest=" + rec.DiffDigest;
        UpgradeExpectedDigestBox.Text = rec.MigrationDigest;
        UpgradePreviewIssuesList.Items.Clear();
        ResetPreviewIssuesState();
        foreach (var i in pv.ParamIssues)
            UpgradePreviewIssuesList.Items.Add("param_issue " + i.Code + " · " + i.Path + " · " + i.Message + " · fix: " + i.Fix);
        foreach (var b in pv.Blockers)
            UpgradePreviewIssuesList.Items.Add("blocker " + b.Code + " · " + b.Path + " · " + b.Message + " · fix: " + b.Fix);
        if (UpgradePreviewIssuesList.Items.Count == 0) ShowRollbackPreviewEmpty();
    }

    private void OnUpgradeRollback(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_CoreNotReady"); return; }
        if (_selectedMigrationId.Length == 0) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_SelectAppliedMigrationRecordFirst"); return; }
        if (UpgradeConfirmCheck.IsChecked != true) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_RollbackRefusedConfirm"); return; }
        if ((UpgradeReasonBox.Text ?? "").Trim().Length == 0) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_RollbackRefusedReason"); return; }
        var expected = (UpgradeExpectedDigestBox.Text ?? "").Trim();
        var call = new RecipeUpgradePageViewModel(svc).Rollback(_selectedMigrationId,
            expected.Length == 0 ? null : expected, UpgradeReasonBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text);
        var res = call.Response;
        if (!res.Ok) { UpgradeResultText.Text = UxText.Get("UxCode_Recipe_RollbackRejectedPrefix") + ErrText(res); return; }
        var rec = call.Value;
        var nr = rec.Applied.NewOrderRef;
        UpgradeResultText.Text = UxText.Get("UxCode_Recipe_ExplicitRollbackPrefix") + rec.Id + " · rollback_of=" + rec.RollbackOf
            + UxText.Get("UxCode_Recipe_NewRevisionPrefix") + nr.RevisionRaw + UxText.Get("UxCode_Recipe_RollbackRestoresSuffix")
            + " · migration_digest=" + rec.MigrationDigest;
        OnUpgradeList(sender, e);
    }

    private void OnUpgradeListKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { e.Handled = true; OnUpgradeDiff(sender, e); }
    }

    private void OnUpgradeMigrationListKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { e.Handled = true; OnUpgradeRollbackPreview(sender, e); }
    }

}
