using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class OrderDetailPage : Page
{
    private string _path = "";

    public OrderDetailPage()
    {
        InitializeComponent();
    }

    private static string Str(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return node.ToJsonString(); }
    }

    private static string Short(string s) => string.IsNullOrEmpty(s) ? "—" : (s.Length > 16 ? s[..12] + "…" : s);

    private static string StateLabel(string state) => state switch
    {
        "draft" => "草稿",
        "released" => "已释放",
        "closed" => "已关闭",
        "archived" => "已归档",
        _ => state
    };

    private static string Number(JsonNode? n) => n?.ToJsonString() ?? "?";

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        _path = e.Parameter as string ?? "";
        Load();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Load();

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void ClearLists()
    {
        InputsList.Items.Clear();
        TargetsList.Items.Clear();
        GatesList.Items.Clear();
        RunsList.Items.Clear();
        HistoryList.Items.Clear();
        RecipeText.Text = "";
    }

    private void Load()
    {
        ClearLists();
        var svc = AppServices.Orders;
        if (svc is null)
        {
            StatusText.Text = "核心尚未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        if (string.IsNullOrWhiteSpace(_path))
        {
            StatusText.Text = "没有生产单路径";
            return;
        }
        var res = svc.Read(_path);
        if (!res.Ok)
        {
            StatusText.Text = "读取失败：" + (res.Error?.Message ?? "未知错误");
            return;
        }
        var doc = res.Result?["order"] as JsonObject;
        if (doc is null)
        {
            StatusText.Text = "读取失败：order 字段缺失";
            return;
        }
        var state = Str(doc["state"]);
        TitleText.Text = Str(doc["title"]);
        StatusText.Text = "状态：" + StateLabel(state) + "（" + state + "）· revision " + Number(doc["revision"]);
        MetaText.Text = "id: " + Str(doc["id"]) + " · 更新 " + Str(doc["updated_at"]) + " · 创建 " + Str(doc["created_at"]);
        NextActionText.Text = "下一步：" + Str(res.Result?["next_action"]) + " · latest_run: " + Short(Str(res.Result?["latest_run"]));
        var le = doc["last_error"] as JsonObject;
        LastErrorText.Text = le is null
            ? "last_error: 无"
            : "last_error: " + Str(le["code"]) + " · " + Str(le["message"]) + " · fix: " + Str(le["fix"]) + " · at " + Str(le["at"]);
        var releaseDigest = Str(doc["release_digest"]);
        DigestText.Text = "release_digest: " + Short(releaseDigest) + " · canonical_digest: " + Short(Str(res.Result?["canonical_digest"]));

        var inputs = doc["inputs"] as JsonArray;
        if (inputs is not null)
            foreach (var inp in inputs.OfType<JsonObject>())
                InputsList.Items.Add(Str(inp["slot"]) + " · " + Str(inp["kind"]) + " · " + (Str(inp["uri"]).Length > 0 ? Str(inp["uri"]) : "（空）") + " · digest=" + Short(Str(inp["digest"])));
        if (inputs is null || inputs.Count == 0) InputsList.Items.Add("（还没有输入）");

        var recipe = doc["recipe"] as JsonObject;
        if (recipe is not null)
            RecipeText.Text = "id=" + Str(recipe["id"]) + " · version=" + Str(recipe["version"]) + " · digest=" + Short(Str(recipe["digest"]));
        else
            RecipeText.Text = "未绑定（null）——draft 需 recipe 锁才能 release";

        var targets = doc["targets"] as JsonArray;
        if (targets is not null)
            foreach (var t in targets.OfType<JsonObject>())
                TargetsList.Items.Add(Str(t["form"]) + " → " + Str(t["format"]) + " · " + Str(t["profile"]) + " · " + (t["required"]?.GetValue<bool>() == true ? "required" : "optional"));
        if (targets is null || targets.Count == 0) TargetsList.Items.Add("（还没有目标）");

        var gates = doc["gates"] as JsonArray;
        if (gates is not null)
            foreach (var g in gates.OfType<JsonObject>())
                GatesList.Items.Add(Str(g["id"]) + " · " + Str(g["mode"]));
        if (gates is null || gates.Count == 0) GatesList.Items.Add("（没有 gate）");

        var runs = doc["runs"] as JsonArray;
        if (runs is not null)
            foreach (var r in runs.OfType<JsonObject>())
                RunsList.Items.Add(Str(r["run_dir"]) + " · run_id " + Str(r["run_id"]) + " · revision " + Number(r["revision"]));
        if (runs is null || runs.Count == 0) RunsList.Items.Add("（还没有 run）");

        var history = doc["history"] as JsonArray;
        if (history is not null)
            foreach (var h in history.OfType<JsonObject>())
                HistoryList.Items.Add(Str(h["at"]) + " · " + Str(h["actor"]) + " · " + Str(h["action"]) + " · r" + Number(h["revision"]) + (Str(h["detail"]).Length > 0 ? " · " + Str(h["detail"]) : ""));
    }
}
