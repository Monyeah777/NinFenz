using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class RecipePage : Page
{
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
        var svc = AppServices.RecipeCards;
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

    private void OnRecipeStart(object sender, RoutedEventArgs e)
    {
        var idx = RecipeList.SelectedIndex;
        if (idx < 0 || idx >= _items.Count) { RecipeStartStatusText.Text = "先选一个 recipe"; return; }
        var svc = AppServices.RecipeCards;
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
}
