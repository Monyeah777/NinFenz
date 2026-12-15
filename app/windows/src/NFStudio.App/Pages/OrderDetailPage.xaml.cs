using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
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

    // ---- V6-02 干跑（只读预演）：只改 DryRun* 控件，失败/成功都不动原页面 state ----
    private readonly System.Collections.Generic.List<string> _drySlotDetails = new();

    private void OnDryRunPlanKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter)
        {
            e.Handled = true;
            RunDryRun();
        }
    }

    private void OnDryRun(object sender, RoutedEventArgs e) => RunDryRun();

    private void ClearDryRun()
    {
        DryRunStatusText.Text = "";
        DryRunDigestText.Text = "";
        DryRunSummaryText.Text = "";
        DryRunSlotDetailText.Text = "";
        DryRunSlotsList.Items.Clear();
        DryRunStepsList.Items.Clear();
        DryRunIssuesList.Items.Clear();
        _drySlotDetails.Clear();
    }

    private void RunDryRun()
    {
        var svc = AppServices.Orders;
        if (svc is null) { DryRunStatusText.Text = "干跑不可用：核心尚未就绪"; return; }
        if (string.IsNullOrWhiteSpace(_path)) { DryRunStatusText.Text = "干跑不可用：没有生产单路径"; return; }
        var planPath = (DryRunPlanPathBox.Text ?? "").Trim();
        if (planPath.Length == 0)
        {
            DryRunStatusText.Text = "干跑未执行：先填 nf-assembly-plan/2 JSON 路径（原页面状态未变）";
            return;
        }
        var res = svc.DryRun(_path, planPath);
        if (!res.Ok)
        {
            DryRunStatusText.Text = "干跑被拒：" + (res.Error?.Code ?? "NF-E-005") + " · " + (res.Error?.Message ?? "未知错误") + " · 修复：" + (res.Error?.Fix ?? "");
            DryRunDigestText.Text = "";
            DryRunSummaryText.Text = "";
            DryRunSlotDetailText.Text = "";
            DryRunSlotsList.Items.Clear();
            DryRunStepsList.Items.Clear();
            DryRunIssuesList.Items.Clear();
            _drySlotDetails.Clear();
            return;
        }
        var dry = res.Result as JsonObject;
        if (dry is null) { DryRunStatusText.Text = "干跑结果缺失（result 不是对象）"; return; }
        RenderDryRun(dry);
    }

    private void RenderDryRun(JsonObject dry)
    {
        ClearDryRun();
        var verdict = Str(dry["verdict"]);
        var blocking = dry["blocking"] as JsonArray ?? new JsonArray();
        var warnings = dry["warnings"] as JsonArray ?? new JsonArray();
        DryRunStatusText.Text = verdict == "ready"
            ? "verdict=ready · 可开跑（这是预报，不是已成功）"
            : "verdict=" + verdict + " · blocked：" + blocking.Count + " 条硬阻断";
        var oref = dry["order_ref"] as JsonObject;
        DryRunDigestText.Text = "dry_run_digest: " + Str(dry["dry_run_digest"]) + " · plan_digest: " + Str(dry["plan_digest"])
            + " · order_ref: " + Str(oref?["order_id"]) + " r" + Number(oref?["revision"]);
        var sum = dry["summary"] as JsonObject;
        if (sum is not null)
            DryRunSummaryText.Text = "summary: steps " + Number(sum["steps_total"]) + "（would_run " + Number(sum["would_run"]) + " / would_gate " + Number(sum["would_gate"])
                + "） · slots " + Number(sum["slots_total"]) + "（bound " + Number(sum["slots_bound"]) + " / missing " + Number(sum["slots_missing"]) + "）";

        var slots = dry["slots"] as JsonArray;
        if (slots is not null)
        {
            for (var i = 0; i < slots.Count; i++)
            {
                if (slots[i] is not JsonObject slot) continue;
                var slotName = Str(slot["slot"]);
                var status = Str(slot["status"]);
                var src = slot["source"] as JsonObject;
                string srcText = src is null ? "—" : Str(src["kind"]) + " " + Str(src["ref"]) + " digest=" + Short(Str(src["digest"]));
                var cands = slot["candidates"] as JsonArray ?? new JsonArray();
                var prod = slot["producers"] as JsonArray ?? new JsonArray();
                var codes = string.Join(",", blocking.OfType<JsonObject>().Where(b => Str(b["path"]) == "$.slots[" + i + "]").Select(b => Str(b["code"])));
                DryRunSlotsList.Items.Add(slotName + " · [" + status + "] · 来源 " + srcText + " · 候选 " + cands.Count + " · 生产 " + string.Join(",", prod.Select(p => Str(p))) + (codes.Length > 0 ? " · 阻断 " + codes : ""));
                var detail = "槽 " + slotName + " [" + status + "] reason: " + Str(slot["reason"]) + "\n来源: " + (src is null ? "无" : src.ToJsonString())
                    + "\n候选: " + cands.ToJsonString() + "\nproducers: " + prod.ToJsonString();
                _drySlotDetails.Add(detail);
            }
        }
        if (slots is null || slots.Count == 0) DryRunSlotsList.Items.Add("（plan.slots 为空）");

        var steps = dry["steps"] as JsonArray;
        if (steps is not null)
            foreach (var s in steps.OfType<JsonObject>())
            {
                var g = s["gate"] as JsonObject;
                var gateText = g is null ? "" : " · gate: " + Str(g["prompt"]) + " block_on=" + Str(g["block_on"]);
                DryRunStepsList.Items.Add(Str(s["id"]) + " · " + Str(s["decision"]) + " · " + Str(s["executor"]) + gateText + " · would_digest=" + Short(Str(s["would_artifact_digest"])));
            }
        foreach (var b in blocking.OfType<JsonObject>())
            DryRunIssuesList.Items.Add("阻断 " + Str(b["code"]) + " " + Str(b["path"]) + " · " + Str(b["message"]) + " → " + Str(b["fix"]));
        foreach (var w in warnings.OfType<JsonObject>())
            DryRunIssuesList.Items.Add("警告 " + Str(w["code"]) + " " + Str(w["path"]) + " · " + Str(w["message"]));
        if (blocking.Count == 0 && warnings.Count == 0) DryRunIssuesList.Items.Add("（没有阻断，也没有警告）");
    }

    private void OnDryRunSlotSelected(object sender, SelectionChangedEventArgs e) => ShowDryRunSlotDetail();
    private void OnDryRunSlotClick(object sender, ItemClickEventArgs e) => ShowDryRunSlotDetail();

    private void OnDryRunSlotsKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter)
        {
            e.Handled = true;
            ShowDryRunSlotDetail();
        }
    }

    private void ShowDryRunSlotDetail()
    {
        var i = DryRunSlotsList.SelectedIndex;
        DryRunSlotDetailText.Text = (i >= 0 && i < _drySlotDetails.Count) ? _drySlotDetails[i] : "";
    }

    // ---- V6-03 装配解释：来源卡（只读；全键盘可达） ----
    private readonly System.Collections.Generic.List<string> _explainFragmentIds = new();
    private readonly System.Collections.Generic.List<string> _explainLinkKinds = new();
    private readonly System.Collections.Generic.List<string> _explainLinkDocs = new();
    private readonly System.Collections.Generic.List<string> _explainLinkRefs = new();
    private readonly System.Collections.Generic.List<string> _explainLinkIds = new();

    private void OnExplain(object sender, RoutedEventArgs e) => LoadExplain();

    private void LoadExplain()
    {
        var svc = AppServices.Orders;
        if (svc is null) { ExplainStatusText.Text = "解释不可用：核心尚未就绪"; return; }
        if (string.IsNullOrWhiteSpace(_path)) { ExplainStatusText.Text = "解释不可用：没有生产单路径"; return; }
        var res = svc.Explain(_path);
        if (!res.Ok)
        {
            ExplainStatusText.Text = "解释不可用：" + (res.Error?.Code ?? "NF-E-005") + " · " + (res.Error?.Message ?? "未知错误");
            ExplainFragmentsList.Items.Clear(); _explainFragmentIds.Clear();
            ExplainCardText.Text = ""; ExplainLinksList.Items.Clear(); ExplainJumpText.Text = "";
            return;
        }
        var cov = res.Result as JsonObject;
        if (cov is null) { ExplainStatusText.Text = "解释结果缺失"; return; }
        ExplainStatusText.Text = "fragments " + Number(cov["total"]) + " · explained " + Number(cov["explained"]) + "/" + Number(cov["total"])
            + " · unexplained " + Number((cov["unexplained"] as JsonArray)?.Count)
            + " · provenance_digest " + Short(Str(cov["provenance_digest"]));
        ExplainFragmentsList.Items.Clear(); _explainFragmentIds.Clear();
        ExplainCardText.Text = ""; ExplainLinksList.Items.Clear(); ExplainJumpText.Text = "";
        if (cov["fragments"] is JsonArray frags)
            foreach (var fo in frags.OfType<JsonObject>())
            {
                var fid = Str(fo["fragment_id"]);
                _explainFragmentIds.Add(fid);
                ExplainFragmentsList.Items.Add(fid + " · 槽 " + (Str(fo["slot"]).Length > 0 ? Str(fo["slot"]) : "—")
                    + " · 生成者 " + Str(fo["generated_by"]) + " · [" + Number(fo["start"]) + "," + Number(fo["end"])
                    + ") · text_digest " + Short(Str(fo["text_digest"])));
            }
    }

    private void OnExplainFragmentSelected(object sender, SelectionChangedEventArgs e) => ShowExplainCardForIndex(ExplainFragmentsList.SelectedIndex);
    private void OnExplainFragmentClick(object sender, ItemClickEventArgs e) => ShowExplainCardForIndex(ExplainFragmentsList.SelectedIndex);

    private void OnExplainFragmentsKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { e.Handled = true; ShowExplainCardForIndex(ExplainFragmentsList.SelectedIndex); }
    }

    private void ShowExplainCardForIndex(int i)
    {
        if (i < 0 || i >= _explainFragmentIds.Count) return;
        var svc = AppServices.Orders;
        if (svc is null) return;
        var res = svc.Explain(_path, _explainFragmentIds[i]);
        if (!res.Ok)
        {
            ExplainCardText.Text = "来源卡不可用：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "");
            return;
        }
        var card = res.Result as JsonObject;
        if (card is null) return;
        var a = card["anchor"] as JsonObject;
        var slots = string.Join(",", (card["slots"] as JsonArray ?? new JsonArray()).OfType<JsonObject>().Select(x => Str(x["slot"]))) ;
        var mod = card["module"] as JsonObject;
        var modtxt = mod is null ? "—" : Str(mod["id"]) + "@" + Str(mod["version"]) + " digest=" + Short(Str(mod["digest"]));
        var assets = string.Join(",", (card["assets"] as JsonArray ?? new JsonArray()).OfType<JsonObject>().Select(x => Str(x["key"])));
        var vars = string.Join(",", (card["variables"] as JsonArray ?? new JsonArray()).OfType<JsonObject>().Select(x => Str(x["name"])));
        var transforms = string.Join(",", (card["transforms"] as JsonArray ?? new JsonArray()).OfType<JsonObject>().Select(x => Str(x["step"]) + "/" + Str(x["executor"])));
        var gate = card["gate"] as JsonObject;
        var gtxt = gate is null ? "—" : Str(gate["step"]) + " " + Str(gate["prompt"]) + " block_on=" + Str(gate["block_on"]);
        ExplainCardText.Text = "来源卡 " + Str(card["fragment_id"])
            + " · 槽 " + (slots.Length > 0 ? slots : "—")
            + " · 模块 " + modtxt
            + " · 资产 " + (assets.Length > 0 ? assets : "—")
            + " · 变量 " + (vars.Length > 0 ? vars : "—")
            + " · 变换 " + (transforms.Length > 0 ? transforms : "—")
            + " · 门 " + gtxt
            + "\nquote: " + (a is null ? "" : Str(a["quote"]))
            + "\nprovenance_digest: " + Str(card["provenance_digest"]);
        ExplainLinksList.Items.Clear(); _explainLinkKinds.Clear(); _explainLinkDocs.Clear(); _explainLinkRefs.Clear(); _explainLinkIds.Clear();
        if (card["links"] is JsonArray links)
            foreach (var lo in links.OfType<JsonObject>())
            {
                _explainLinkKinds.Add(Str(lo["kind"]));
                _explainLinkDocs.Add(Str(lo["doc"]));
                _explainLinkRefs.Add(Str(lo["ref"]));
                _explainLinkIds.Add(Str(lo["id"]));
                ExplainLinksList.Items.Add(Str(lo["kind"]) + " → " + Str(lo["doc"]) + ":" + Str(lo["ref"]) + " · " + Str(lo["id"]));
            }
        ExplainJumpText.Text = "";
    }

    private void OnExplainLinkSelected(object sender, SelectionChangedEventArgs e) => ShowExplainJumpForIndex(ExplainLinksList.SelectedIndex);

    private void OnExplainLinksKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { e.Handled = true; ShowExplainJumpForIndex(ExplainLinksList.SelectedIndex); }
    }

    private void ShowExplainJumpForIndex(int i)
    {
        if (i < 0 || i >= _explainLinkKinds.Count) return;
        ExplainJumpText.Text = "跳到源对象 → " + _explainLinkKinds[i] + " · " + _explainLinkDocs[i] + ":" + _explainLinkRefs[i] + " · id=" + _explainLinkIds[i];
    }

    private void OnExplainBack(object sender, RoutedEventArgs e)
    {
        ExplainJumpText.Text = "";
        ExplainFragmentsList.Focus(FocusState.Programmatic);
    }
}
