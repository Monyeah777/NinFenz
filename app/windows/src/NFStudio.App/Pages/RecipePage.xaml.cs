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
        StatusText.Text = recipes.Count == 0 ? "没有配方。" : recipes.Count + " 个配方";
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
            RecipeCardStatusText.Text = "先选一个 recipe";
            RecipeStartButton.IsEnabled = false;
            return;
        }
        var svc = _svc.RecipeCards;
        if (svc is null) { RecipeCardStatusText.Text = "核心尚未就绪，做法卡不可用"; RecipeStartButton.IsEnabled = false; return; }
        var call = new RecipeCardPageViewModel(svc).CardForRecipe(_items[idx].Id);
        var res = call.Response;
        if (!res.Ok)
        {
            RecipeCardStatusText.Text = "做法卡读取失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · " + (res.Error?.Fix ?? "");
            RecipeStartButton.IsEnabled = false;
            return;
        }
        var c = call.Value;
        var status = c.Status;
        RecipeCardStatusText.Text = "status=" + status + " · runnable=" + (c.RunnableText == "true" ? "true" : "false");
        RecipeCardTitleText.Text = c.Title + " · v" + c.RecipeVersion + " · form=" + c.Form;
        RecipeCardPurposeText.Text = "目的: " + c.Purpose + "（" + c.PurposeFrom + "）";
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
        if (status == "ready") RecipeStartStatusText.Text = "做法卡可跑：点「跑这个」走 order-new 建 draft（不 release / 不 run）";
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
        if (idx < 0 || idx >= _items.Count) { RecipeStartStatusText.Text = "先选一个 recipe"; return; }
        var svc = _svc.RecipeCards;
        if (svc is null) { RecipeStartStatusText.Text = "核心尚未就绪"; return; }
        var call = new RecipeCardPageViewModel(svc).StartDraft(_items[idx].Id);
        var res = call.Response;
        if (!res.Ok)
        {
            RecipeStartStatusText.Text = "建 draft 失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · " + (res.Error?.Fix ?? "");
            return;
        }
        var path = call.Value.Path;
        RecipeStartStatusText.Text = "已建 draft 生产单（state=draft，未 release / 未 run）：" + path;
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
        if (svc is null) { UpgradeStatusText.Text = "核心尚未就绪：" + (_svc.Error ?? ""); return; }
        var call = new RecipeUpgradePageViewModel(svc).Upgrades(null);
        var res = call.Response;
        if (!res.Ok) { UpgradeStatusText.Text = "扫描升级候选失败：" + ErrText(res); return; }
        var r = call.Value;
        UpgradeList.Items.Clear(); AffectedOrdersList.Items.Clear();
        _upgradeItems.Clear(); _affectedItems.Clear();
        foreach (var it in r.Items)
        {
            _upgradeItems.Add(it);
            var sameVer = it.SameVersionDiffDigest;
            var tag = sameVer ? "同版本异 digest（不冒充同版）" : it.SemverRelation;
            UpgradeList.Items.Add(it.RecipeId + " · " + it.From.Version + " → " + it.To.Version
                + " · [" + tag + "] · breaking=" + it.BreakingRaw + " · 受影响=" + it.AffectedCountRaw);
            foreach (var ao in it.Affected)
            {
                _affectedItems.Add(ao);
                AffectedOrdersList.Items.Add(ao.OrderId + "@r" + ao.RevisionRaw + " · state=" + ao.State
                    + " · is_current=" + ao.IsCurrentRaw + " · " + it.RecipeId + " "
                    + it.From.Version + " → " + it.To.Version);
            }
        }
        UpgradeStatusText.Text = "只读扫描完成（未改任何旧单/旧 recipe）：升级候选 " + r.ItemsCount + " 个 · 受影响旧单 revisions "
            + _affectedItems.Count + " 个。旧单不自动升级；新单才用新版。选候选→对比 diff；选受影响旧单→迁移预览（只读）。";
        UpgradeLinksText.Text = "关联：V6-07 地址解析（nf://recipe/<id>@<version>，只读）· V6-08 做法卡（选 recipe 点「看做法卡」，只读派生）· V6-16 运行锁（预览/applied 的 old_lock_digest 保留；nf lock show/verify 查旧锁；旧锁不因迁移被改）。";
    }

    private void OnUpgradeSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = UpgradeList.SelectedIndex;
        if (i < 0 || i >= _upgradeItems.Count) return;
        var it = _upgradeItems[i];
        _upgradeRecipeId = it.RecipeId;
        _upgradeFromDigest = it.From.Digest;
        _upgradeToDigest = it.To.Digest;
        UpgradeStatusText.Text = "已选升级候选 " + _upgradeRecipeId + " " + it.From.Version + " → " + it.To.Version
            + "；点「对比两版 diff」看字段级 breaking（文字标记，不只颜色）。旧/新 digest=" + ShortDigest(_upgradeFromDigest) + " → " + ShortDigest(_upgradeToDigest);
        UpgradeLinksText.Text = "V6-07 地址：nf://recipe/" + _upgradeRecipeId + "@" + it.To.Version
            + " · V6-08 做法卡：选 recipe 后点「看做法卡」· V6-16 运行锁：迁移记 old_lock_digest；新 revision 无 run 不冒充有锁（new_lock_digest=null）。";
    }

    private void OnAffectedOrderSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = AffectedOrdersList.SelectedIndex;
        if (i < 0 || i >= _affectedItems.Count) return;
        var a = _affectedItems[i];
        UpgradeOrderIdBox.Text = a.OrderId;
        UpgradeRevisionBox.Text = "";
        UpgradeStatusText.Text = "已选受影响旧单 " + a.OrderId + "@r" + a.RevisionRaw + "（state=" + a.State
            + "，is_current=" + a.IsCurrentRaw + "）。预览/迁移只作用于当前 revision；历史旧快照只读留作基线。点「迁移预览（只读）」。";
    }

    private void OnUpgradeDiff(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeStatusText.Text = "核心尚未就绪"; return; }
        if (UpgradeList.SelectedIndex < 0) { UpgradeStatusText.Text = "先点「扫描升级候选」并选一个候选"; return; }
        var call = new RecipeUpgradePageViewModel(svc).Diff(_upgradeRecipeId, _upgradeFromDigest, _upgradeToDigest);
        var res = call.Response;
        if (!res.Ok) { UpgradeStatusText.Text = "diff 失败：" + ErrText(res); return; }
        var d = call.Value;
        var sev = d.Severity;
        UpgradeDiffSummaryText.Text = "diff（只读）· " + d.From.Id + " " + d.From.Version + " → " + d.To.Version
            + " · same=" + d.SameRaw + " · same_version_diff_digest=" + d.SameVersionDiffDigestRaw
            + " · breaking=" + sev.BreakingRaw + " · compatible=" + sev.CompatibleRaw
            + " · reasons=" + sev.ReasonsRaw + "\nfrom.digest=" + d.FromDigest + "\nto.digest=" + d.ToDigest
            + "\ndiff_digest=" + d.DiffDigest;
        UpgradeDiffList.Items.Clear();
        foreach (var ch in d.Changes)
        {
            var breaking = ch.Breaking;
            var mark = breaking ? "⚠ BREAKING" : "✓ ok";
            UpgradeDiffList.Items.Add("[" + ch.Kind + "] " + mark + " · " + ch.Path + " · reason=" + ch.Reason
                + "\n  old=" + ch.OldRaw + "\n  new=" + ch.NewRaw);
        }
        if (d.ChangesCount == 0) UpgradeDiffList.Items.Add("（无字段变更；same=" + d.SameRaw + "）");
        UpgradeStatusText.Text = "diff 完成（只读，不改旧 recipe/旧单）：" + d.ChangesCount + " 条变更；breaking 用「⚠ BREAKING」文字+符号，不只靠颜色。";
    }

    private void OnUpgradePreview(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradePreviewStatusText.Text = "核心尚未就绪"; return; }
        var orderId = (UpgradeOrderIdBox.Text ?? "").Trim();
        if (orderId.Length == 0) { UpgradePreviewStatusText.Text = "先从受影响旧单列表选一张单（或填 order id）"; return; }
        if (_upgradeToDigest.Length == 0) { UpgradePreviewStatusText.Text = "先点「扫描升级候选」并选候选（确定目标新 recipe）"; return; }
        int? rev = int.TryParse((UpgradeRevisionBox.Text ?? "").Trim(), out var rr) ? rr : null;
        var call = new RecipeUpgradePageViewModel(svc).Preview(_upgradeRecipeId, _upgradeToDigest, orderId,
            UpgradeParametersBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text, rev);
        if (call.MissingRecipe) { UpgradePreviewStatusText.Text = "找不到目标新 recipe 快照（先显式登记到 <root>/recipes/）"; return; }
        var res = call.Response;
        if (!res.Ok)
        {
            UpgradePreviewStatusText.Text = "预览失败（未写盘）：" + ErrText(res);
            UpgradePreviewDigestText.Text = ""; UpgradePreviewIssuesList.Items.Clear();
            return;
        }
        var rec = call.Value;
        var pv = rec.Preview;
        UpgradePreviewStatusText.Text = "只读预览（未写盘）· impact=" + pv.Impact + " · can_build=" + pv.CanBuild
            + " · dry_run_verdict=" + pv.DryRunVerdictRaw + " · parameters_source=" + pv.ParametersSource
            + "\nparameters=" + pv.ParametersRaw + "\n  effective=" + pv.EffectiveParametersRaw + " · defaulted=" + pv.DefaultedRaw
            + "\norder_ref=" + rec.OrderRef.OrderId + "@r" + rec.OrderRef.RevisionRaw
            + " · from=" + rec.FromVersion + " → to=" + rec.ToVersion;
        UpgradePreviewDigestText.Text = "preview migration_digest（= expected_preview_digest）=" + rec.MigrationDigest
            + " · diff_digest=" + rec.DiffDigest + " · id=" + rec.Id;
        UpgradeExpectedDigestBox.Text = rec.MigrationDigest;
        UpgradePreviewIssuesList.Items.Clear();
        foreach (var i in pv.ParamIssues)
            UpgradePreviewIssuesList.Items.Add("param_issue " + i.Code + " · " + i.Path + " · " + i.Message + " · fix: " + i.Fix);
        foreach (var b in pv.Blockers)
            UpgradePreviewIssuesList.Items.Add("blocker " + b.Code + " · " + b.Path + " · " + b.Message + " · fix: " + b.Fix);
        if (UpgradePreviewIssuesList.Items.Count == 0)
            UpgradePreviewIssuesList.Items.Add("（无参数问题/阻断；can_build=" + pv.CanBuild + "。没有 plan 时 can_build=unknown，不冒充通过）");
        UpgradeStatusText.Text = "预览完成：impact=" + pv.Impact + "；迁移必须勾选确认+填原因，用上面的 expected_preview_digest 显式 apply（或 stay 继续旧版）。";
    }

    private bool GateUpgradeWrite(out string expected)
    {
        expected = (UpgradeExpectedDigestBox.Text ?? "").Trim();
        if (UpgradeConfirmCheck.IsChecked != true) { UpgradeResultText.Text = "拒绝写入：先勾选「我确认…」（迁移/继续/回滚必须显式确认）"; return false; }
        if ((UpgradeReasonBox.Text ?? "").Trim().Length == 0) { UpgradeResultText.Text = "拒绝写入：原因不能为空（写入迁移记录审计）"; return false; }
        if (expected.Length == 0) { UpgradeResultText.Text = "拒绝写入：先预览拿到 migration_digest（expected_preview_digest）"; return false; }
        return true;
    }

    private void OnUpgradeApply(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeResultText.Text = "核心尚未就绪"; return; }
        if (!GateUpgradeWrite(out var expected)) return;
        var orderId = (UpgradeOrderIdBox.Text ?? "").Trim();
        int? rev = int.TryParse((UpgradeRevisionBox.Text ?? "").Trim(), out var rr) ? rr : null;
        var call = new RecipeUpgradePageViewModel(svc).Apply(_upgradeRecipeId, _upgradeToDigest, orderId, expected,
            UpgradeReasonBox.Text, UpgradeParametersBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text, rev);
        if (call.MissingRecipe) { UpgradeResultText.Text = "找不到目标新 recipe 快照（先扫描并选中更新候选；新 recipe 必须登记在 <root>/recipes/）"; return; }
        var res = call.Response;
        if (!res.Ok) { UpgradeResultText.Text = "迁移被拒绝/失败（旧单未改）：" + ErrText(res); return; }
        var rec = call.Value;
        var nr = rec.Applied.NewOrderRef;
        var ver = rec.Applied.Verification;
        UpgradeResultText.Text = "已显式迁移：state=" + rec.State + " · 记录 " + rec.Id + " · 新 revision r" + nr.RevisionRaw
            + " · 旧 revision 保留为快照、旧 recipe 未改；release_digest=" + ShortDigest(rec.Applied.ReleaseDigest)
            + " · migration_digest=" + rec.MigrationDigest
            + "\n迁移后校验：param_ok=" + ver.ParamOkRaw + " · can_build=" + ver.CanBuild + " · dry_run_verdict=" + ver.DryRunVerdictRaw
            + "\n可回滚：选中该迁移记录→回滚预览（只读）→勾选确认+原因→回滚（追加 reverse 记录+新 revision）。";
        OnUpgradeList(sender, e);
    }

    private void OnUpgradeStay(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeResultText.Text = "核心尚未就绪"; return; }
        if (!GateUpgradeWrite(out var expected)) return;
        var orderId = (UpgradeOrderIdBox.Text ?? "").Trim();
        int? rev = int.TryParse((UpgradeRevisionBox.Text ?? "").Trim(), out var rr) ? rr : null;
        var call = new RecipeUpgradePageViewModel(svc).Stay(_upgradeRecipeId, _upgradeToDigest, orderId, expected,
            UpgradeReasonBox.Text, UpgradeParametersBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text, rev);
        if (call.MissingRecipe) { UpgradeResultText.Text = "找不到目标新 recipe 快照（先扫描并选中候选）"; return; }
        var res = call.Response;
        if (!res.Ok) { UpgradeResultText.Text = "继续旧版被拒绝/失败：" + ErrText(res); return; }
        var rec = call.Value;
        UpgradeResultText.Text = "已显式继续旧版：state=" + rec.State + " · decision.kind=" + rec.Decision.Kind
            + " · 记录 " + rec.Id + " · 旧单/旧 recipe 零改，未写新 revision（只追加 rejected 记录）。migration_digest=" + rec.MigrationDigest;
        OnUpgradeList(sender, e);
    }

    private void OnUpgradeList(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeVerifyText.Text = "核心尚未就绪"; return; }
        var call = new RecipeUpgradePageViewModel(svc).List(null);
        var res = call.Response;
        if (!res.Ok) { UpgradeVerifyText.Text = "读取迁移记录失败：" + ErrText(res); return; }
        var r = call.Value;
        UpgradeMigrationList.Items.Clear(); _migrationItems.Clear();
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
        if (r.ItemsCount == 0) UpgradeMigrationList.Items.Add("（还没有迁移/继续/回滚记录）");
        foreach (var bad in r.Invalid)
            UpgradeMigrationList.Items.Add("坏记录 " + bad.File + " · " + bad.Code + " · " + bad.Message);
        UpgradeVerifyText.Text = "迁移记录（只读）· total=" + r.TotalRaw + " · invalid=" + r.InvalidCount
            + "。选中记录后可「回滚预览」「复核」或「回滚」（回滚必须确认+原因）。";
    }

    private void OnUpgradeMigrationSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = UpgradeMigrationList.SelectedIndex;
        if (i < 0 || i >= _migrationItems.Count) return;
        var m = _migrationItems[i];
        _selectedMigrationId = m.Id;
        var dec = m.Decision;
        UpgradeVerifyText.Text = "已选迁移记录 " + _selectedMigrationId + " · state=" + m.State + " · kind=" + dec.Kind
            + " · by=" + dec.By + " · at=" + dec.At + " · reason=" + dec.Reason
            + "\nfrom=" + m.FromVersion + " → to=" + m.ToVersion + " · diff_digest=" + m.DiffDigest
            + " · migration_digest=" + m.MigrationDigest;
    }

    private void OnUpgradeVerify(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeVerifyText.Text = "核心尚未就绪"; return; }
        if (_selectedMigrationId.Length == 0) { UpgradeVerifyText.Text = "先在迁移记录列表选一条记录"; return; }
        var call = new RecipeUpgradePageViewModel(svc).Verify(_selectedMigrationId);
        var res = call.Response;
        if (!res.Ok) { UpgradeVerifyText.Text = "复核失败：" + ErrText(res); return; }
        var r = call.Value;
        var lines = new List<string> {
            "复核（只读）· " + _selectedMigrationId + " · ok=" + r.OkRaw + " · verdict=" + r.Verdict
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
        if (svc is null) { UpgradePreviewStatusText.Text = "核心尚未就绪"; return; }
        if (_selectedMigrationId.Length == 0) { UpgradePreviewStatusText.Text = "先在迁移记录列表选一条 applied 的迁移记录"; return; }
        var call = new RecipeUpgradePageViewModel(svc).RollbackPreview(_selectedMigrationId, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text);
        var res = call.Response;
        if (!res.Ok) { UpgradePreviewStatusText.Text = "回滚预览被拒（未写盘）：" + ErrText(res); return; }
        var rec = call.Value;
        var pv = rec.Preview;
        UpgradePreviewStatusText.Text = "回滚预览（只读，未写盘）· rollback_of=" + rec.RollbackOf + " · impact=" + pv.Impact
            + " · can_build=" + pv.CanBuild + " · from=" + rec.FromVersion + " → to=" + rec.ToVersion;
        UpgradePreviewDigestText.Text = "回滚预览 migration_digest（可作 expected_preview_digest）=" + rec.MigrationDigest
            + " · diff_digest=" + rec.DiffDigest;
        UpgradeExpectedDigestBox.Text = rec.MigrationDigest;
        UpgradePreviewIssuesList.Items.Clear();
        foreach (var i in pv.ParamIssues)
            UpgradePreviewIssuesList.Items.Add("param_issue " + i.Code + " · " + i.Path + " · " + i.Message + " · fix: " + i.Fix);
        foreach (var b in pv.Blockers)
            UpgradePreviewIssuesList.Items.Add("blocker " + b.Code + " · " + b.Path + " · " + b.Message + " · fix: " + b.Fix);
        if (UpgradePreviewIssuesList.Items.Count == 0) UpgradePreviewIssuesList.Items.Add("（回滚预览无参数问题/阻断）");
    }

    private void OnUpgradeRollback(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeResultText.Text = "核心尚未就绪"; return; }
        if (_selectedMigrationId.Length == 0) { UpgradeResultText.Text = "先在迁移记录列表选一条 applied 的迁移记录"; return; }
        if (UpgradeConfirmCheck.IsChecked != true) { UpgradeResultText.Text = "拒绝回滚：先勾选「我确认…」（回滚必须显式确认+原因）"; return; }
        if ((UpgradeReasonBox.Text ?? "").Trim().Length == 0) { UpgradeResultText.Text = "拒绝回滚：原因不能为空"; return; }
        var expected = (UpgradeExpectedDigestBox.Text ?? "").Trim();
        var call = new RecipeUpgradePageViewModel(svc).Rollback(_selectedMigrationId,
            expected.Length == 0 ? null : expected, UpgradeReasonBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text);
        var res = call.Response;
        if (!res.Ok) { UpgradeResultText.Text = "回滚被拒绝/失败（旧记录未删、无半迁移）：" + ErrText(res); return; }
        var rec = call.Value;
        var nr = rec.Applied.NewOrderRef;
        UpgradeResultText.Text = "已显式回滚：reverse 记录 " + rec.Id + " · rollback_of=" + rec.RollbackOf
            + " · 新 revision r" + nr.RevisionRaw + " 恢复旧 recipe/参数/refs/release_digest · 旧迁移记录保留并标 rolled_back"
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
