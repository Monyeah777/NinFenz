using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

public sealed partial class RecipePage : Page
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

    private static string Str(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return ""; }
    }

    private static string Raw(JsonNode? node) => node is null ? "" : node.ToJsonString();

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
        var res = svc.CardForRecipe(_items[idx].Id);
        if (!res.Ok)
        {
            RecipeCardStatusText.Text = "做法卡读取失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · " + (res.Error?.Fix ?? "");
            RecipeStartButton.IsEnabled = false;
            return;
        }
        var c = res.Result as JsonObject ?? new JsonObject();
        var status = Str(c["status"]);
        RecipeCardStatusText.Text = "status=" + status + " · runnable=" + (Str(c["runnable"]) == "true" ? "true" : "false");
        RecipeCardTitleText.Text = Str(c["title"]) + " · v" + Str(c["recipe_ref"]?["version"]) + " · form=" + Str(c["form"]);
        RecipeCardPurposeText.Text = "目的: " + Str(c["purpose"]) + "（" + Str(c["purpose_from"]) + "）";
        RecipeCardDigestText.Text = "card_id=" + Str(c["card_id"]) + " · card_digest=" + Str(c["card_digest"]) + " · source_digest=" + Str(c["source_digest"]);

        var ins = new List<string>();
        if (c["inputs"] is JsonArray ia) foreach (var n in ia) if (n is JsonObject io)
            ins.Add(Str(io["slot"]) + " " + Str(io["name"]) + " required=" + Raw(io["required"]) + " " + Str(io["kind"]) + " from=" + Str(io["from"]) + (io["example"] is null || Str(io["example"]).Length == 0 ? " example=unknown" : " example=yes"));
        RecipeCardInputsText.Text = "inputs(" + ins.Count + "): " + string.Join(" | ", ins);

        var outs = new List<string>();
        if (c["outputs"] is JsonArray oa) foreach (var n in oa) if (n is JsonObject oo)
            outs.Add(Str(oo["label"]) + " / " + Str(oo["form"]) + " from=" + Str(oo["from"]));
        RecipeCardOutputsText.Text = "outputs(" + outs.Count + "): " + string.Join(" | ", outs);

        var cons = new List<string>();
        if (c["constraints"] is JsonArray ca) foreach (var n in ca) if (n is JsonObject co)
            cons.Add(Str(co["text"]) + " [" + Str(co["source"]) + "]");
        RecipeCardConstraintsText.Text = "constraints(" + cons.Count + "): " + string.Join(" | ", cons);

        var gates = new List<string>();
        if (c["gates"] is JsonArray ga) foreach (var n in ga) if (n is JsonObject go)
            gates.Add("step=" + Str(go["step"]) + " block_on=" + Str(go["block_on"]) + " prompt=" + Str(go["prompt"]));
        RecipeCardGatesText.Text = "gates(" + gates.Count + "): " + string.Join(" | ", gates);

        var ex = c["example"] as JsonObject;
        RecipeCardExampleText.Text = "example: " + Str(ex?["name"]) + " · last_result=" + Str(ex?["last_result"])
            + " · expected=" + Str(ex?["expected_output_digest"]) + " · run_ref=" + Str(ex?["run_ref"]);
        RecipeCardCostText.Text = "cost_hint: " + Str(c["cost_hint"]?["basis"]) + " · " + Str(c["cost_hint"]?["note"]);
        var sg = c["signals"] as JsonObject;
        RecipeCardSignalsText.Text = "signals(" + Str(sg?["window"]) + "): runs=" + Raw(sg?["runs"])
            + " · p50_ms=" + Raw(sg?["latency"]?["p50_ms"]) + " · p95_ms=" + Raw(sg?["latency"]?["p95_ms"])
            + " · errors.rate_ppm=" + Raw(sg?["errors"]?["rate_ppm"]) + " · saturation=" + Raw(sg?["saturation"]?["basis"])
            + " · as_of=" + Str(sg?["as_of"]);

        var gaps = new List<string>();
        if (c["gaps"] is JsonArray ga2) foreach (var n in ga2) if (n is JsonObject go)
            gaps.Add(Str(go["code"]) + " " + Str(go["message"]) + " · fix: " + Str(go["fix"]));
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
        var res = svc.StartDraft(_items[idx].Id);
        if (!res.Ok)
        {
            RecipeStartStatusText.Text = "建 draft 失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · " + (res.Error?.Fix ?? "");
            return;
        }
        var path = Str(res.Result?["path"]);
        RecipeStartStatusText.Text = "已建 draft 生产单（state=draft，未 release / 未 run）：" + path;
        if (path.Length > 0) Frame.Navigate(typeof(OrderDetailPage), path);
    }

    // ---------------- V6-18 做法升级与迁移（diff / 受影响旧单 / 预览 / 迁移 / 继续旧版 / 回滚）
    private readonly List<JsonObject> _upgradeItems = new();
    private readonly List<JsonObject> _affectedItems = new();
    private readonly List<JsonObject> _migrationItems = new();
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
        var res = svc.Upgrades(null);
        if (!res.Ok) { UpgradeStatusText.Text = "扫描升级候选失败：" + ErrText(res); return; }
        var r = res.Result as JsonObject ?? new JsonObject();
        var items = r["items"] as JsonArray ?? new JsonArray();
        UpgradeList.Items.Clear(); AffectedOrdersList.Items.Clear();
        _upgradeItems.Clear(); _affectedItems.Clear();
        foreach (var n in items)
        {
            if (n is not JsonObject it) continue;
            _upgradeItems.Add(it);
            var sameVer = it["same_version_diff_digest"]?.GetValue<bool>() == true;
            var tag = sameVer ? "同版本异 digest（不冒充同版）" : Str(it["semver_relation"]);
            UpgradeList.Items.Add(Str(it["recipe_id"]) + " · " + Str(it["from"]?["version"]) + " → " + Str(it["to"]?["version"])
                + " · [" + tag + "] · breaking=" + Raw(it["breaking"]) + " · 受影响=" + Raw(it["affected_count"]));
            if (it["affected"] is JsonArray af)
                foreach (var an in af)
                    if (an is JsonObject ao)
                    {
                        _affectedItems.Add(ao);
                        AffectedOrdersList.Items.Add(Str(ao["order_id"]) + "@r" + Raw(ao["revision"]) + " · state=" + Str(ao["state"])
                            + " · is_current=" + Raw(ao["is_current"]) + " · " + Str(it["recipe_id"]) + " "
                            + Str(it["from"]?["version"]) + " → " + Str(it["to"]?["version"]));
                    }
        }
        UpgradeStatusText.Text = "只读扫描完成（未改任何旧单/旧 recipe）：升级候选 " + items.Count + " 个 · 受影响旧单 revisions "
            + _affectedItems.Count + " 个。旧单不自动升级；新单才用新版。选候选→对比 diff；选受影响旧单→迁移预览（只读）。";
        UpgradeLinksText.Text = "关联：V6-07 地址解析（nf://recipe/<id>@<version>，只读）· V6-08 做法卡（选 recipe 点「看做法卡」，只读派生）· V6-16 运行锁（预览/applied 的 old_lock_digest 保留；nf lock show/verify 查旧锁；旧锁不因迁移被改）。";
    }

    private void OnUpgradeSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = UpgradeList.SelectedIndex;
        if (i < 0 || i >= _upgradeItems.Count) return;
        var it = _upgradeItems[i];
        _upgradeRecipeId = Str(it["recipe_id"]);
        _upgradeFromDigest = Str(it["from"]?["digest"]);
        _upgradeToDigest = Str(it["to"]?["digest"]);
        UpgradeStatusText.Text = "已选升级候选 " + _upgradeRecipeId + " " + Str(it["from"]?["version"]) + " → " + Str(it["to"]?["version"])
            + "；点「对比两版 diff」看字段级 breaking（文字标记，不只颜色）。旧/新 digest=" + ShortDigest(_upgradeFromDigest) + " → " + ShortDigest(_upgradeToDigest);
        UpgradeLinksText.Text = "V6-07 地址：nf://recipe/" + _upgradeRecipeId + "@" + Str(it["to"]?["version"])
            + " · V6-08 做法卡：选 recipe 后点「看做法卡」· V6-16 运行锁：迁移记 old_lock_digest；新 revision 无 run 不冒充有锁（new_lock_digest=null）。";
    }

    private void OnAffectedOrderSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = AffectedOrdersList.SelectedIndex;
        if (i < 0 || i >= _affectedItems.Count) return;
        var a = _affectedItems[i];
        UpgradeOrderIdBox.Text = Str(a["order_id"]);
        UpgradeRevisionBox.Text = "";
        UpgradeStatusText.Text = "已选受影响旧单 " + Str(a["order_id"]) + "@r" + Raw(a["revision"]) + "（state=" + Str(a["state"])
            + "，is_current=" + Raw(a["is_current"]) + "）。预览/迁移只作用于当前 revision；历史旧快照只读留作基线。点「迁移预览（只读）」。";
    }

    private void OnUpgradeDiff(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeStatusText.Text = "核心尚未就绪"; return; }
        if (UpgradeList.SelectedIndex < 0) { UpgradeStatusText.Text = "先点「扫描升级候选」并选一个候选"; return; }
        var res = svc.Diff(_upgradeRecipeId, _upgradeFromDigest, _upgradeToDigest);
        if (!res.Ok) { UpgradeStatusText.Text = "diff 失败：" + ErrText(res); return; }
        var d = res.Result as JsonObject ?? new JsonObject();
        var sev = d["severity"] as JsonObject;
        UpgradeDiffSummaryText.Text = "diff（只读）· " + Str(d["from"]?["recipe_id"]) + " " + Str(d["from"]?["version"]) + " → " + Str(d["to"]?["version"])
            + " · same=" + Raw(d["same"]) + " · same_version_diff_digest=" + Raw(d["same_version_diff_digest"])
            + " · breaking=" + Raw(sev?["breaking"]) + " · compatible=" + Raw(sev?["compatible"])
            + " · reasons=" + Raw(sev?["reasons"]) + "\nfrom.digest=" + Str(d["from"]?["digest"]) + "\nto.digest=" + Str(d["to"]?["digest"])
            + "\ndiff_digest=" + Str(d["diff_digest"]);
        UpgradeDiffList.Items.Clear();
        var changes = d["changes"] as JsonArray ?? new JsonArray();
        foreach (var n in changes)
            if (n is JsonObject ch)
            {
                var breaking = ch["breaking"]?.GetValue<bool>() == true;
                var mark = breaking ? "⚠ BREAKING" : "✓ ok";
                UpgradeDiffList.Items.Add("[" + Str(ch["kind"]) + "] " + mark + " · " + Str(ch["path"]) + " · reason=" + Str(ch["reason"])
                    + "\n  old=" + Raw(ch["old"]) + "\n  new=" + Raw(ch["new"]));
            }
        if (changes.Count == 0) UpgradeDiffList.Items.Add("（无字段变更；same=" + Raw(d["same"]) + "）");
        UpgradeStatusText.Text = "diff 完成（只读，不改旧 recipe/旧单）：" + changes.Count + " 条变更；breaking 用「⚠ BREAKING」文字+符号，不只靠颜色。";
    }

    private void OnUpgradePreview(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradePreviewStatusText.Text = "核心尚未就绪"; return; }
        var orderId = (UpgradeOrderIdBox.Text ?? "").Trim();
        if (orderId.Length == 0) { UpgradePreviewStatusText.Text = "先从受影响旧单列表选一张单（或填 order id）"; return; }
        if (_upgradeToDigest.Length == 0) { UpgradePreviewStatusText.Text = "先点「扫描升级候选」并选候选（确定目标新 recipe）"; return; }
        var newRecipe = svc.RecipeByDigest(_upgradeRecipeId, _upgradeToDigest);
        if (newRecipe is null) { UpgradePreviewStatusText.Text = "找不到目标新 recipe 快照（先显式登记到 <root>/recipes/）"; return; }
        int? rev = int.TryParse((UpgradeRevisionBox.Text ?? "").Trim(), out var rr) ? rr : null;
        var res = svc.Preview(orderId, newRecipe, UpgradeParametersBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text, rev);
        if (!res.Ok)
        {
            UpgradePreviewStatusText.Text = "预览失败（未写盘）：" + ErrText(res);
            UpgradePreviewDigestText.Text = ""; UpgradePreviewIssuesList.Items.Clear();
            return;
        }
        var rec = res.Result as JsonObject ?? new JsonObject();
        var pv = rec["preview"] as JsonObject ?? new JsonObject();
        UpgradePreviewStatusText.Text = "只读预览（未写盘）· impact=" + Str(pv["impact"]) + " · can_build=" + Str(pv["can_build"])
            + " · dry_run_verdict=" + Raw(pv["dry_run_verdict"]) + " · parameters_source=" + Str(pv["parameters_source"])
            + "\nparameters=" + Raw(pv["parameters"]) + "\n  effective=" + Raw(pv["effective_parameters"]) + " · defaulted=" + Raw(pv["defaulted"])
            + "\norder_ref=" + Str(rec["order_ref"]?["order_id"]) + "@r" + Raw(rec["order_ref"]?["revision"])
            + " · from=" + Str(rec["from"]?["version"]) + " → to=" + Str(rec["to"]?["version"]);
        UpgradePreviewDigestText.Text = "preview migration_digest（= expected_preview_digest）=" + Str(rec["migration_digest"])
            + " · diff_digest=" + Str(rec["diff_digest"]) + " · id=" + Str(rec["id"]);
        UpgradeExpectedDigestBox.Text = Str(rec["migration_digest"]);
        UpgradePreviewIssuesList.Items.Clear();
        if (pv["param_issues"] is JsonArray pi)
            foreach (var n in pi)
                if (n is JsonObject i)
                    UpgradePreviewIssuesList.Items.Add("param_issue " + Str(i["code"]) + " · " + Str(i["path"]) + " · " + Str(i["message"]) + " · fix: " + Str(i["fix"]));
        if (pv["blockers"] is JsonArray bl)
            foreach (var n in bl)
                if (n is JsonObject b)
                    UpgradePreviewIssuesList.Items.Add("blocker " + Str(b["code"]) + " · " + Str(b["path"]) + " · " + Str(b["message"]) + " · fix: " + Str(b["fix"]));
        if (UpgradePreviewIssuesList.Items.Count == 0)
            UpgradePreviewIssuesList.Items.Add("（无参数问题/阻断；can_build=" + Str(pv["can_build"]) + "。没有 plan 时 can_build=unknown，不冒充通过）");
        UpgradeStatusText.Text = "预览完成：impact=" + Str(pv["impact"]) + "；迁移必须勾选确认+填原因，用上面的 expected_preview_digest 显式 apply（或 stay 继续旧版）。";
    }

    private bool GateUpgradeWrite(out string expected)
    {
        expected = (UpgradeExpectedDigestBox.Text ?? "").Trim();
        if (UpgradeConfirmCheck.IsChecked != true) { UpgradeResultText.Text = "拒绝写入：先勾选「我确认…」（迁移/继续/回滚必须显式确认）"; return false; }
        if ((UpgradeReasonBox.Text ?? "").Trim().Length == 0) { UpgradeResultText.Text = "拒绝写入：原因不能为空（写入迁移记录审计）"; return false; }
        if (expected.Length == 0) { UpgradeResultText.Text = "拒绝写入：先预览拿到 migration_digest（expected_preview_digest）"; return false; }
        return true;
    }

    private JsonObject? TargetRecipe()
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null || _upgradeToDigest.Length == 0) return null;
        return svc.RecipeByDigest(_upgradeRecipeId, _upgradeToDigest);
    }


    private void OnUpgradeApply(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeResultText.Text = "核心尚未就绪"; return; }
        if (!GateUpgradeWrite(out var expected)) return;
        var recipe = TargetRecipe();
        if (recipe is null) { UpgradeResultText.Text = "找不到目标新 recipe 快照（先扫描并选中更新候选；新 recipe 必须登记在 <root>/recipes/）"; return; }
        var orderId = (UpgradeOrderIdBox.Text ?? "").Trim();
        int? rev = int.TryParse((UpgradeRevisionBox.Text ?? "").Trim(), out var rr) ? rr : null;
        var res = svc.Apply(orderId, recipe, expected, true, UpgradeReasonBox.Text, "user", UpgradeParametersBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text, rev);
        if (!res.Ok) { UpgradeResultText.Text = "迁移被拒绝/失败（旧单未改）：" + ErrText(res); return; }
        var rec = res.Result as JsonObject ?? new JsonObject();
        var nr = rec["applied"]?["new_order_ref"] as JsonObject;
        var ver = rec["applied"]?["verification"] as JsonObject;
        UpgradeResultText.Text = "已显式迁移：state=" + Str(rec["state"]) + " · 记录 " + Str(rec["id"]) + " · 新 revision r" + Raw(nr?["revision"])
            + " · 旧 revision 保留为快照、旧 recipe 未改；release_digest=" + ShortDigest(Str(nr?["release_digest"]))
            + " · migration_digest=" + Str(rec["migration_digest"])
            + "\n迁移后校验：param_ok=" + Raw(ver?["param_ok"]) + " · can_build=" + Str(ver?["can_build"]) + " · dry_run_verdict=" + Raw(ver?["dry_run_verdict"])
            + "\n可回滚：选中该迁移记录→回滚预览（只读）→勾选确认+原因→回滚（追加 reverse 记录+新 revision）。";
        OnUpgradeList(sender, e);
    }

    private void OnUpgradeStay(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeResultText.Text = "核心尚未就绪"; return; }
        if (!GateUpgradeWrite(out var expected)) return;
        var recipe = TargetRecipe();
        if (recipe is null) { UpgradeResultText.Text = "找不到目标新 recipe 快照（先扫描并选中候选）"; return; }
        var orderId = (UpgradeOrderIdBox.Text ?? "").Trim();
        int? rev = int.TryParse((UpgradeRevisionBox.Text ?? "").Trim(), out var rr) ? rr : null;
        var res = svc.Stay(orderId, recipe, expected, true, UpgradeReasonBox.Text, "user", UpgradeParametersBox.Text, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text, rev);
        if (!res.Ok) { UpgradeResultText.Text = "继续旧版被拒绝/失败：" + ErrText(res); return; }
        var rec = res.Result as JsonObject ?? new JsonObject();
        UpgradeResultText.Text = "已显式继续旧版：state=" + Str(rec["state"]) + " · decision.kind=" + Str(rec["decision"]?["kind"])
            + " · 记录 " + Str(rec["id"]) + " · 旧单/旧 recipe 零改，未写新 revision（只追加 rejected 记录）。migration_digest=" + Str(rec["migration_digest"]);
        OnUpgradeList(sender, e);
    }

    private void OnUpgradeList(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeVerifyText.Text = "核心尚未就绪"; return; }
        var res = svc.List(null);
        if (!res.Ok) { UpgradeVerifyText.Text = "读取迁移记录失败：" + ErrText(res); return; }
        var r = res.Result as JsonObject ?? new JsonObject();
        var items = r["items"] as JsonArray ?? new JsonArray();
        UpgradeMigrationList.Items.Clear(); _migrationItems.Clear();
        foreach (var n in items)
            if (n is JsonObject m)
            {
                _migrationItems.Add(m);
                var dec = m["decision"] as JsonObject;
                UpgradeMigrationList.Items.Add(Str(m["id"]) + " · state=" + Str(m["state"]) + " · kind=" + Str(dec?["kind"])
                    + " · " + Str(m["order_ref"]?["order_id"]) + "@r" + Raw(m["order_ref"]?["revision"])
                    + " → new_rev=" + Raw(m["applied"]?["new_order_ref"]?["revision"])
                    + " · rollback_of=" + Str(m["rollback_of"]) + " · rolled_back_by=" + Str(m["rolled_back_by"])
                    + " · reason=" + Str(dec?["reason"]));
            }
        if (items.Count == 0) UpgradeMigrationList.Items.Add("（还没有迁移/继续/回滚记录）");
        if (r["invalid"] is JsonArray inv)
            foreach (var n in inv)
                if (n is JsonObject bad)
                    UpgradeMigrationList.Items.Add("坏记录 " + Str(bad["file"]) + " · " + Str(bad["error"]?["code"]) + " · " + Str(bad["error"]?["message"]));
        UpgradeVerifyText.Text = "迁移记录（只读）· total=" + Raw(r["total"]) + " · invalid=" + ((r["invalid"] as JsonArray)?.Count ?? 0)
            + "。选中记录后可「回滚预览」「复核」或「回滚」（回滚必须确认+原因）。";
    }

    private void OnUpgradeMigrationSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = UpgradeMigrationList.SelectedIndex;
        if (i < 0 || i >= _migrationItems.Count) return;
        var m = _migrationItems[i];
        _selectedMigrationId = Str(m["id"]);
        var dec = m["decision"] as JsonObject;
        UpgradeVerifyText.Text = "已选迁移记录 " + _selectedMigrationId + " · state=" + Str(m["state"]) + " · kind=" + Str(dec?["kind"])
            + " · by=" + Str(dec?["by"]) + " · at=" + Str(dec?["at"]) + " · reason=" + Str(dec?["reason"])
            + "\nfrom=" + Str(m["from"]?["version"]) + " → to=" + Str(m["to"]?["version"]) + " · diff_digest=" + Str(m["diff_digest"])
            + " · migration_digest=" + Str(m["migration_digest"]);
    }

    private void OnUpgradeVerify(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradeVerifyText.Text = "核心尚未就绪"; return; }
        if (_selectedMigrationId.Length == 0) { UpgradeVerifyText.Text = "先在迁移记录列表选一条记录"; return; }
        var res = svc.Verify(_selectedMigrationId);
        if (!res.Ok) { UpgradeVerifyText.Text = "复核失败：" + ErrText(res); return; }
        var r = res.Result as JsonObject ?? new JsonObject();
        var lines = new List<string> {
            "复核（只读）· " + _selectedMigrationId + " · ok=" + Raw(r["ok"]) + " · verdict=" + Str(r["verdict"])
                + " · state=" + Str(r["state"]) + " · digest_match=" + Raw(r["digest_match"]),
            "checks=" + Raw(r["checks"]),
        };
        if (r["issues"] is JsonArray iss)
            foreach (var n in iss)
                if (n is JsonObject it)
                    lines.Add("issue " + Str(it["code"]) + " · " + Str(it["path"]) + " · " + Str(it["message"]) + " · fix: " + Str(it["fix"]));
        UpgradeVerifyText.Text = string.Join("\n", lines);
    }

    private void OnUpgradeRollbackPreview(object sender, RoutedEventArgs e)
    {
        var svc = _svc.RecipeUpgrades;
        if (svc is null) { UpgradePreviewStatusText.Text = "核心尚未就绪"; return; }
        if (_selectedMigrationId.Length == 0) { UpgradePreviewStatusText.Text = "先在迁移记录列表选一条 applied 的迁移记录"; return; }
        var res = svc.RollbackPreview(_selectedMigrationId, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text);
        if (!res.Ok) { UpgradePreviewStatusText.Text = "回滚预览被拒（未写盘）：" + ErrText(res); return; }
        var rec = res.Result as JsonObject ?? new JsonObject();
        var pv = rec["preview"] as JsonObject ?? new JsonObject();
        UpgradePreviewStatusText.Text = "回滚预览（只读，未写盘）· rollback_of=" + Str(rec["rollback_of"]) + " · impact=" + Str(pv["impact"])
            + " · can_build=" + Str(pv["can_build"]) + " · from=" + Str(rec["from"]?["version"]) + " → to=" + Str(rec["to"]?["version"]);
        UpgradePreviewDigestText.Text = "回滚预览 migration_digest（可作 expected_preview_digest）=" + Str(rec["migration_digest"])
            + " · diff_digest=" + Str(rec["diff_digest"]);
        UpgradeExpectedDigestBox.Text = Str(rec["migration_digest"]);
        UpgradePreviewIssuesList.Items.Clear();
        if (pv["param_issues"] is JsonArray pi)
            foreach (var n in pi)
                if (n is JsonObject i)
                    UpgradePreviewIssuesList.Items.Add("param_issue " + Str(i["code"]) + " · " + Str(i["path"]) + " · " + Str(i["message"]) + " · fix: " + Str(i["fix"]));
        if (pv["blockers"] is JsonArray bl)
            foreach (var n in bl)
                if (n is JsonObject b)
                    UpgradePreviewIssuesList.Items.Add("blocker " + Str(b["code"]) + " · " + Str(b["path"]) + " · " + Str(b["message"]) + " · fix: " + Str(b["fix"]));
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
        var res = svc.Rollback(_selectedMigrationId, true, UpgradeReasonBox.Text, "user",
            expected.Length == 0 ? null : expected, UpgradePlanPathBox.Text, UpgradeInventoryPathBox.Text);
        if (!res.Ok) { UpgradeResultText.Text = "回滚被拒绝/失败（旧记录未删、无半迁移）：" + ErrText(res); return; }
        var rec = res.Result as JsonObject ?? new JsonObject();
        var nr = rec["applied"]?["new_order_ref"] as JsonObject;
        UpgradeResultText.Text = "已显式回滚：reverse 记录 " + Str(rec["id"]) + " · rollback_of=" + Str(rec["rollback_of"])
            + " · 新 revision r" + Raw(nr?["revision"]) + " 恢复旧 recipe/参数/refs/release_digest · 旧迁移记录保留并标 rolled_back"
            + " · migration_digest=" + Str(rec["migration_digest"]);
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
