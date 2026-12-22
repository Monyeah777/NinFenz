using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class OrderDetailPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private string _path = "";
    private string _orderIdForReflow = "";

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
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _path = e.Parameter as string ?? "";
        Load();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Load();

    private void OnReflow(object sender, RoutedEventArgs e)
    {
        if (string.IsNullOrWhiteSpace(_orderIdForReflow)) { ReflowJumpStatusText.Text = "订单尚未载入"; return; }
        Frame.Navigate(typeof(ReflowPage), _orderIdForReflow);
    }

    private void OnCopyAddress(object sender, RoutedEventArgs e)
    {
        var text = (AddressText.Text ?? "").Replace("对象地址: ", "").Trim();
        if (text.Length == 0) { CopyAddressStatusText.Text = "没有地址可复制"; return; }
        Exception? lastCopyError = null;
        for (var copyAttempt = 0; copyAttempt < 3; copyAttempt++)
        {
            try
            {
                var pkg = new Windows.ApplicationModel.DataTransfer.DataPackage();
                pkg.SetText(text);
                Windows.ApplicationModel.DataTransfer.Clipboard.SetContent(pkg);
                CopyAddressStatusText.Text = "已复制: " + text;
                return;
            }
            catch (Exception ex)
            {
                lastCopyError = ex;
                Thread.Sleep(120);
            }
        }
        var copyMsg = lastCopyError?.Message;
        if (string.IsNullOrWhiteSpace(copyMsg)) copyMsg = lastCopyError?.GetType().Name + " 0x" + (lastCopyError?.HResult ?? 0).ToString("X8");
        CopyAddressStatusText.Text = "复制失败: " + copyMsg;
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
        var svc = _svc.Orders;
        if (svc is null)
        {
            StatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试");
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
        _reproOrderId = Str(doc["id"]);
        _orderIdForReflow = Str(doc["id"]);
        ClearRepro();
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
        AddressText.Text = "对象地址: nf://order/" + Str(doc["id"]);
        BuildParamForm(doc);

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
        var svc = _svc.Orders;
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

    // ---- V6-05 可满足性预检（只读）：只改 CanBuild* 控件；不建 run、不写盘 ----
    private readonly System.Collections.Generic.List<string> _canBuildBlockerDetails = new();
    private readonly System.Collections.Generic.List<string> _canBuildBlockerPaths = new();

    private void OnCanBuildToggle(object sender, RoutedEventArgs e)
    {
        var show = CanBuildPanel.Visibility != Visibility.Visible;
        CanBuildPanel.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        CanBuildToggleButton.Content = show ? "收起可满足性预检（V6-05）" : "展开可满足性预检（V6-05）";
    }

    private void OnCanBuild(object sender, RoutedEventArgs e) => RunCanBuild();

    private void ClearCanBuild()
    {
        CanBuildVerdictText.Text = "";
        CanBuildDigestText.Text = "";
        CanBuildSummaryText.Text = "";
        CanBuildRequirementsList.Items.Clear();
        CanBuildBlockersList.Items.Clear();
        CanBuildBlockerDetailText.Text = "";
        CanBuildJumpText.Text = "";
        _canBuildBlockerDetails.Clear();
        _canBuildBlockerPaths.Clear();
    }

    private void RunCanBuild()
    {
        var svc = _svc.Orders;
        if (svc is null) { CanBuildVerdictText.Text = "预检不可用：核心尚未就绪"; return; }
        if (string.IsNullOrWhiteSpace(_path)) { CanBuildVerdictText.Text = "预检不可用：没有生产单路径"; return; }
        var planPath = (DryRunPlanPathBox.Text ?? "").Trim();
        if (planPath.Length == 0)
        {
            CanBuildVerdictText.Text = "预检未执行：先在上方填 nf-assembly-plan/2 JSON 路径（原页面状态未变）";
            return;
        }
        var invPath = (CanBuildInventoryPathBox.Text ?? "").Trim();
        var res = svc.CanBuild(_path, planPath, invPath);
        if (!res.Ok)
        {
            ClearCanBuild();
            CanBuildVerdictText.Text = "预检被拒：" + (res.Error?.Code ?? "NF-E-005") + " · " + (res.Error?.Message ?? "未知错误") + " · 修复：" + (res.Error?.Fix ?? "");
            return;
        }
        var cb = res.Result as JsonObject;
        if (cb is null) { CanBuildVerdictText.Text = "预检结果缺失（result 不是对象）"; return; }
        RenderCanBuild(cb);
    }

    private void RenderCanBuild(JsonObject cb)
    {
        ClearCanBuild();
        var verdict = Str(cb["verdict"]);
        var verdictZh = verdict switch
        {
            "can_build" => "可满足：给了 witness（存在性，不是已成功）",
            "cannot_build" => "不可满足：按下面 blockers 的修法补齐",
            "unknown" => "未知：搜索未穷尽或缺 inventory —— 不能当可跑",
            _ => verdict
        };
        CanBuildVerdictText.Text = "verdict=" + verdict + " · " + verdictZh;
        var oref = cb["order_ref"] as JsonObject;
        CanBuildDigestText.Text = "can_build_digest: " + Str(cb["can_build_digest"])
            + " · plan_digest: " + Str(cb["plan_digest"]) + " · inventory_digest: " + Str(cb["inventory_digest"])
            + " · order " + Str(oref?["order_id"]) + " r" + Number(oref?["revision"]);
        var sum = cb["summary"] as JsonObject;
        var sr = cb["search"] as JsonObject;
        if (sum is not null)
            CanBuildSummaryText.Text = "summary: requirements " + Number(sum["requirements_total"])
                + "（met " + Number(sum["met"]) + " / unmet " + Number(sum["unmet"]) + " / unknown " + Number(sum["unknown"])
                + "） · blockers " + Number(sum["blockers"]) + " · node " + Number(sr?["nodes"]) + "/" + Number(sr?["limit"])
                + " hit_limit=" + Str(sr?["hit_limit"]) + " exhausted=" + Str(sr?["exhausted"]);
        var reqs = cb["requirements"] as JsonArray;
        if (reqs is not null)
            foreach (var r in reqs.OfType<JsonObject>())
            {
                var ev = r["evidence"] as JsonObject;
                var evText = ev is null ? "" : (Str(ev["producer"]).Length > 0 ? "producer " + Str(ev["producer"]) : Str(ev["detail"]));
                CanBuildRequirementsList.Items.Add(Str(r["id"]) + " · [" + Str(r["status"]) + "] · " + Str(r["path"]) + " · " + evText);
            }
        var blockers = cb["blockers"] as JsonArray ?? new JsonArray();
        foreach (var b in blockers.OfType<JsonObject>())
        {
            var fixes = b["fix_options"] as JsonArray ?? new JsonArray();
            var detail = "阻断 " + Str(b["id"]) + " [" + Str(b["kind"]) + "] " + Str(b["path"]) + "\n"
                + "缺什么：" + Str(b["message"]) + "\n"
                + "为什么：" + Str(b["reason"]) + "（" + Str(b["reason_code"]) + "）\n";
            foreach (var f in fixes.OfType<JsonObject>())
                detail += "修法：" + Str(f["action"]) + " → " + Str(f["target"]) + " · " + Str(f["why"]) + "\n";
            if (Str(b["fix_note"]).Length > 0) detail += "说明：" + Str(b["fix_note"]) + "\n";
            detail += "条件：" + string.Join(",", (b["requirements"] as JsonArray ?? new JsonArray()).Select(x => Str(x)));
            _canBuildBlockerDetails.Add(detail);
            _canBuildBlockerPaths.Add(Str(b["path"]));
            CanBuildBlockersList.Items.Add(Str(b["id"]) + " · [" + Str(b["kind"]) + "] " + Str(b["path"]) + " · " + Str(b["message"]) + " · 修法 " + fixes.Count + " 条");
        }
        if (blockers.Count == 0)
            CanBuildBlockersList.Items.Add(verdict == "unknown" ? "（unknown：没有可判定的阻断；见 gap）" : "（没有阻断）");
    }

    private void OnCanBuildBlockerSelected(object sender, SelectionChangedEventArgs e) => ShowCanBuildBlockerDetail(false);
    private void OnCanBuildBlockerClick(object sender, ItemClickEventArgs e) => ShowCanBuildBlockerDetail(true);

    private void OnCanBuildBlockersKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter)
        {
            e.Handled = true;
            ShowCanBuildBlockerDetail(true);
        }
    }

    private static int PtrIndex(string p, int start)
    {
        if (start < 0 || start >= p.Length) return -1;
        var end = p.IndexOf(']', start);
        if (end <= start) return -1;
        return int.TryParse(p.Substring(start, end - start), out var x) ? x : -1;
    }

    private static string JumpLabel(string p)
    {
        if (p.StartsWith("$.plan.slots[")) return "槽位 plan.slots[" + PtrIndex(p, "$.plan.slots[".Length) + "]";
        if (p.StartsWith("$.plan.steps[")) return "步骤 plan.steps[" + PtrIndex(p, "$.plan.steps[".Length) + "]";
        if (p.StartsWith("$.plan.assets[")) return "资产 plan.assets[" + PtrIndex(p, "$.plan.assets[".Length) + "]";
        if (p.StartsWith("$.plan.modules[")) return "模块 plan.modules[" + PtrIndex(p, "$.plan.modules[".Length) + "]";
        if (p.StartsWith("$.order.gates[")) return "门 order.gates[" + PtrIndex(p, "$.order.gates[".Length) + "]";
        if (p.StartsWith("$.order.inputs[")) return "输入 order.inputs[" + PtrIndex(p, "$.order.inputs[".Length) + "]";
        return "相关字段 " + p;
    }

    private void ShowCanBuildBlockerDetail(bool jump)
    {
        var i = CanBuildBlockersList.SelectedIndex;
        CanBuildBlockerDetailText.Text = (i >= 0 && i < _canBuildBlockerDetails.Count) ? _canBuildBlockerDetails[i] : "";
        if (i < 0 || i >= _canBuildBlockerPaths.Count) { CanBuildJumpText.Text = ""; return; }
        var p = _canBuildBlockerPaths[i];
        if (!jump) { CanBuildJumpText.Text = "跳到：" + JumpLabel(p) + "（Enter 定位）"; return; }
        // 跳到相关槽/step：干跑列表已有结果时直接选中对应项；资产/模块/门按 pointer 文案定位。
        var idx = -1;
        if (p.StartsWith("$.plan.slots[")) idx = PtrIndex(p, "$.plan.slots[".Length);
        if (p.StartsWith("$.plan.slots[") && idx >= 0 && idx < DryRunSlotsList.Items.Count)
        {
            DryRunSlotsList.SelectedIndex = idx;
            ShowDryRunSlotDetail();
            CanBuildJumpText.Text = "跳到：槽位 plan.slots[" + idx + "] · 已在干跑槽列表定位（" + DryRunSlotsList.Items[idx] + "）";
            return;
        }
        if (p.StartsWith("$.plan.steps[") && idx >= 0 && idx < DryRunStepsList.Items.Count)
        {
            DryRunStepsList.SelectedIndex = idx;
            CanBuildJumpText.Text = "跳到：步骤 plan.steps[" + idx + "] · 已在干跑步骤列表定位";
            return;
        }
        CanBuildJumpText.Text = "跳到：" + JumpLabel(p) + "（按 path 定位；干跑列表未加载时先点「干跑」）";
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
        var svc = _svc.Orders;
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
        var svc = _svc.Orders;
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


    // ---------------- V6-09 装配参数：从 param-table 自动生成控件（不手写字段清单）
    private readonly Dictionary<string, Control> _paramControls = new();
    private string _paramOrderId = "";

    private void BuildParamForm(JsonObject doc)
    {
        _paramControls.Clear();
        ParamFormPanel.Children.Clear();
        ParamStatusText.Text = "";
        _paramOrderId = Str(doc["id"]);
        var svc = _svc.Orders;
        if (svc is null) return;
        var res = svc.ParamsView(doc);
        if (!res.Ok) { ParamStatusText.Text = "参数表不可用：" + (res.Error?.Message ?? ""); ParamSaveButton.IsEnabled = false; return; }
        var root = res.Result as JsonObject;
        if (root?["has_schema"]?.GetValue<bool>() != true)
        {
            ParamStatusText.Text = "该 recipe 未声明 parameter_schema（无参数字段）";
            ParamSaveButton.IsEnabled = false;
            return;
        }
        var table = root?["table"] as JsonObject;
        var rows = table?["rows"] as JsonArray ?? new JsonArray();
        var check = root?["check"] as JsonObject;
        var eff = check?["effective"] as JsonObject;
        foreach (var rn in rows)
        {
            if (rn is not JsonObject rr) continue;
            var name = Str(rr["name"]);
            if (name.Length == 0) continue;
            var title = Str(rr["title"]);
            if (title.Length == 0) title = name;
            var ty = Str(rr["type"]);
            var req = rr["required"]?.GetValue<bool>() == true;
            var label = new TextBlock
            {
                Text = title + " (" + name + ") · " + ty + (req ? " · 必填" : " · 可选")
                    + (Str(rr["description"]).Length > 0 ? " · " + Str(rr["description"]) : ""),
                TextWrapping = TextWrapping.Wrap,
            };
            Control ctl;
            var en = rr["enum"] as JsonArray;
            if (en is not null && en.Count > 0)
            {
                var cb = new ComboBox();
                foreach (var e in en) cb.Items.Add(Str(e));
                cb.SelectedItem = eff?[name] is null ? (en.Count > 0 ? Str(en[0]) : null) : Str(eff?[name]);
                ctl = cb;
            }
            else if (ty == "boolean")
            {
                ctl = new CheckBox { IsChecked = eff?[name]?.GetValue<bool>() == true };
            }
            else
            {
                ctl = new TextBox { Text = eff?[name] is null ? "" : RawText(eff![name]) };
            }
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(ctl, name);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetAutomationId(ctl, "ParamField_" + name);
            _paramControls[name] = ctl;
            ParamFormPanel.Children.Add(label);
            ParamFormPanel.Children.Add(ctl);
        }
        ParamStatusText.Text = "参数表: " + rows.Count + " 行 · schema_digest=" + Str(table?["schema_digest"]);
        ParamSaveButton.IsEnabled = Str(doc["state"]) == "draft";
    }

    private static string RawText(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? n.ToJsonString(); } catch { return n.ToJsonString(); }
    }

    private void OnParamSave(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Orders;
        if (svc is null) { ParamStatusText.Text = "核心尚未就绪"; return; }
        var vals = new JsonObject();
        foreach (var kv in _paramControls)
        {
            if (kv.Value is ComboBox cb) vals[kv.Key] = Str(cb.SelectedItem as string);
            else if (kv.Value is CheckBox ck) vals[kv.Key] = ck.IsChecked == true;
            else if (kv.Value is TextBox tb)
            {
                var raw = tb.Text ?? "";
                JsonNode? parsed = null;
                try { parsed = JsonNode.Parse(raw); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
                vals[kv.Key] = parsed is JsonValue ? parsed : JsonValue.Create(raw);
            }
        }
        var res = svc.SetParams(_paramOrderId, vals);
        if (!res.Ok)
        {
            ParamStatusText.Text = "保存被拒：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · " + (res.Error?.Fix ?? "");
            return;
        }
        ParamStatusText.Text = "已保存 parameters（draft）";
        Load();
    }

    // ---------------- V6-10 一键复现包：导出 / 只读校验 / 全新 root 重建（同一 core op，同一报告/摘要）
    private string _reproOrderId = "";

    private void ClearRepro()
    {
        ReproOutputsList.Items.Clear();
        ReproMissingList.Items.Clear();
        ReproDivergenceList.Items.Clear();
        ReproDigestText.Text = "";
        ReproStatusText.Text = "";
    }

    private void AddReproMissing(JsonNode? root)
    {
        var missing = root?["missing"] as JsonArray;
        if (missing is not null)
            foreach (var m in missing.OfType<JsonObject>())
                ReproMissingList.Items.Add("缺件 " + Str(m["kind"]) + " · slot=" + Str(m["slot"]) + " · " + Str(m["reason"]) + " · expected=" + Short(Str(m["expected_digest"])) + " · where=" + Str(m["where"]) + " · fix: " + Str(m["fix"]));
        if (missing is null || missing.Count == 0) ReproMissingList.Items.Add("（无缺件）");
    }

    private void AddReproDivergences(JsonNode? root)
    {
        var divs = root?["divergences"] as JsonArray;
        if (divs is not null)
            foreach (var d in divs.OfType<JsonObject>())
                ReproDivergenceList.Items.Add(Str(d["code"]) + " · " + Str(d["path"]) + " · " + Str(d["message"]) + " · fix: " + Str(d["fix"]));
        if (divs is null || divs.Count == 0) ReproDivergenceList.Items.Add("（无分歧）");
    }

    private void OnReproExport(object sender, RoutedEventArgs e)
    {
        ClearRepro();
        var svc = _svc.Orders;
        if (svc is null) { ReproStatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var outDir = (ReproOutDirBox.Text ?? "").Trim();
        var res = svc.ExportReproBundle(_reproOrderId, outDir);
        if (!res.Ok) { ReproStatusText.Text = "导出失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? ""); return; }
        var r = res.Result as JsonObject;
        var ok = r?["ok"]?.GetValue<bool>() == true;
        ReproDigestText.Text = "bundle_id=" + Str(r?["bundle_id"]) + " · repro_digest=" + Str(r?["repro_digest"]) + " · state=" + Str(r?["state"]);
        ReproBundlePathBox.Text = Str(r?["bundle_dir"]);
        ReproStatusText.Text = (ok ? "复现包已导出（complete）" : "复现包不完整（incomplete；已 fail-closed，不产近似结果）") + " · outputs=" + ((r?["outputs"] as JsonArray)?.Count ?? 0) + " · " + Str(r?["bundle_dir"]);
        AddReproMissing(r);
        AddReproDivergences(r);
    }

    private void OnReproVerify(object sender, RoutedEventArgs e)
    {
        ClearRepro();
        var svc = _svc.Orders;
        if (svc is null) { ReproStatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var dir = (ReproBundlePathBox.Text ?? "").Trim();
        var res = svc.VerifyReproBundle(dir);
        if (!res.Ok) { ReproStatusText.Text = "校验失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? ""); return; }
        var r = res.Result as JsonObject;
        var ok = r?["ok"]?.GetValue<bool>() == true;
        ReproDigestText.Text = "bundle_id=" + Str(r?["bundle_id"]) + " · repro_digest=" + Str(r?["repro_digest"]) + " · state=" + Str(r?["state"]);
        ReproStatusText.Text = (ok ? "校验通过（pass）" : "校验未通过（fail）") + " · bag_valid=" + Number(r?["bag_valid"]) + " · crate_valid=" + Number(r?["crate_valid"]) + " · bundle_valid=" + Number(r?["bundle_valid"]);
        var outs = r?["outputs"] as JsonArray;
        if (outs is not null)
            foreach (var o in outs.OfType<JsonObject>())
                ReproOutputsList.Items.Add(Str(o["path"]) + " [" + Str(o["state"]) + "] rule=" + Str(o["compare_rule"]));
        if (outs is null || outs.Count == 0) ReproOutputsList.Items.Add("（无输出声明）");
        AddReproMissing(r);
        AddReproDivergences(r);
    }

    private void OnReproRebuild(object sender, RoutedEventArgs e)
    {
        ClearRepro();
        var svc = _svc.Orders;
        if (svc is null) { ReproStatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var dir = (ReproBundlePathBox.Text ?? "").Trim();
        var outRoot = (ReproOutDirBox.Text ?? "").Trim();
        var confirm = ReproConfirmGatesCheck.IsChecked == true;
        var res = svc.RebuildReproBundle(dir, outRoot, confirm);
        if (!res.Ok) { ReproStatusText.Text = "重建失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? ""); return; }
        var r = res.Result as JsonObject;
        var ok = r?["ok"]?.GetValue<bool>() == true;
        var sm = r?["summary"] as JsonObject;
        ReproDigestText.Text = "bundle_id=" + Str(r?["bundle_id"]) + " · repro_digest=" + Str(r?["repro_digest"]) + " · state=" + Str(r?["state"]);
        ReproStatusText.Text = (ok ? "重建通过（逐输出按声明规则一致）" : "重建未通过（fail-closed，不产近似结果）") + " · matched=" + Number(sm?["matched"]) + " differs=" + Number(sm?["differs"]) + " missing=" + Number(sm?["missing"]) + " extra=" + Number(sm?["extra"]) + " · run_dir=" + Str(r?["run_dir"]);
        var outs = r?["outputs"] as JsonArray;
        if (outs is not null)
            foreach (var o in outs.OfType<JsonObject>())
                ReproOutputsList.Items.Add(Str(o["path"]) + " [" + Str(o["state"]) + "] rule=" + Str(o["rule"]) + " expected=" + Short(Str(o["expected_sha256"])) + " actual=" + Short(Str(o["actual_sha256"])));
        if (outs is null || outs.Count == 0) ReproOutputsList.Items.Add("（无输出比对）");
        AddReproMissing(r);
        AddReproDivergences(r);
    }


    // ---------------- V6-16 运行锁（只读展示 + 显式换锁；与 CLI/MCP 同 core op 同 lock_digest）

    private void ClearLock()
    {
        LockDigestText.Text = "";
        LockStatusText.Text = "";
        LockPackagesList.Items.Clear();
        LockUpgradesList.Items.Clear();
        LockIssuesList.Items.Clear();
    }

    private void FillLockPackages(JsonObject? lockData)
    {
        var pkgs = lockData?["packages"] as JsonArray;
        if (pkgs is not null)
            foreach (var p in pkgs.OfType<JsonObject>())
                LockPackagesList.Items.Add(Str(p["kind"]) + ":" + Str(p["id"]) + "@" + Str(p["version"]) + " · digest=" + Str(p["digest"]));
        if (pkgs is null || pkgs.Count == 0) LockPackagesList.Items.Add("（锁内没有 packages）");
        var caps = lockData?["capabilities"] as JsonObject;
        if (caps is not null)
            LockPackagesList.Items.Add("capabilities · registry_digest=" + Str(caps["registry_digest"]) + " · used=" + ((caps["used"] as JsonArray)?.Count ?? 0));
    }

    private void FillLockUpgrades(JsonObject? up)
    {
        var rows = up?["available_upgrades"] as JsonArray;
        if (rows is not null)
            foreach (var u in rows.OfType<JsonObject>())
            {
                var incompatible = u["incompatible"]?.GetValue<bool>() == true;
                var tag = incompatible ? "不相容" : "兼容";
                var change = Str(u["change"]);
                LockUpgradesList.Items.Add("[" + tag + " · " + Str(u["semver_relation"]) + (change == "digest_drift" ? " · 同版本异内容" : "") + "] "
                    + Str(u["kind"]) + ":" + Str(u["id"]) + " " + Str(u["locked_version"]) + " → " + Str(u["current_version"]) + " · 仅提示（不改旧锁；新单才用新版本）");
            }
        if (rows is null || rows.Count == 0) LockUpgradesList.Items.Add("（没有可用升级）");
    }

    private void FillLockIssues(JsonObject? r)
    {
        var missing = r?["missing"] as JsonArray;
        if (missing is not null)
            foreach (var m in missing.OfType<JsonObject>())
                LockIssuesList.Items.Add("缺件 " + Str(m["kind"]) + ":" + Str(m["id"]) + "@" + Str(m["version"])
                    + " · expected=" + Str(m["expected_digest"]) + " · " + Str(m["reason"]) + " · fix: " + Str(m["fix"]));
        var issues = r?["issues"] as JsonArray;
        if (issues is not null)
            foreach (var it in issues.OfType<JsonObject>())
                LockIssuesList.Items.Add("问题 " + Str(it["code"]) + " · " + Str(it["path"]) + " · " + Str(it["message"]) + " · fix: " + Str(it["fix"]));
        if ((missing?.Count ?? 0) == 0 && (issues?.Count ?? 0) == 0) LockIssuesList.Items.Add("（无缺件 / 无校验问题）");
    }

    private void OnLockShow(object sender, RoutedEventArgs e)
    {
        ClearLock();
        var svc = _svc.Orders;
        if (svc is null || string.IsNullOrWhiteSpace(_reproOrderId)) { LockStatusText.Text = "核心/订单尚未就绪：" + (_svc.Error ?? "请先载入订单"); return; }
        var res = svc.LockShow(_reproOrderId);
        if (!res.Ok) { LockStatusText.Text = "读取运行锁失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? ""); return; }
        var r = res.Result as JsonObject;
        var lockObj = r?["lock"] as JsonObject;
        LockDigestText.Text = "lock_digest=" + Str(r?["lock_digest"]) + " · source=" + Str(r?["source"]) + " · " + Str(r?["lock_path"]);
        LockStatusText.Text = "运行锁已读取（只读）：旧锁不被升级修改；旧单按旧锁重建；换锁必须显式确认+原因。";
        FillLockPackages(lockObj);
        if (r?["upgrades"] is JsonObject up) FillLockUpgrades(up); else LockUpgradesList.Items.Add("（未发现 catalog：无升级提示，不猜、不改锁）");
    }

    private void OnLockUpgrades(object sender, RoutedEventArgs e)
    {
        ClearLock();
        var svc = _svc.Orders;
        if (svc is null || string.IsNullOrWhiteSpace(_reproOrderId)) { LockStatusText.Text = "核心/订单尚未就绪：" + (_svc.Error ?? "请先载入订单"); return; }
        var res = svc.LockUpgrades(_reproOrderId);
        if (!res.Ok) { LockStatusText.Text = "读取升级提示失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? ""); return; }
        var r = res.Result as JsonObject;
        LockDigestText.Text = "lock_digest=" + Str(r?["lock_digest"]) + " · advisory=true · changes_lock=false";
        LockStatusText.Text = "有可用升级（仅提示；不改旧锁；新单才用新版本）。换锁必须显式操作：填原因 + 勾选确认后点「升级并换锁」。";
        FillLockUpgrades(r);
    }

    private void OnLockVerify(object sender, RoutedEventArgs e)
    {
        ClearLock();
        var svc = _svc.Orders;
        if (svc is null || string.IsNullOrWhiteSpace(_reproOrderId)) { LockStatusText.Text = "核心/订单尚未就绪：" + (_svc.Error ?? "请先载入订单"); return; }
        var res = svc.LockVerify(_reproOrderId);
        if (!res.Ok) { LockStatusText.Text = "校验运行锁失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? ""); return; }
        var r = res.Result as JsonObject;
        var ok = r?["ok"]?.GetValue<bool>() == true;
        LockDigestText.Text = "lock_digest=" + Str(r?["lock_digest"]) + " · computed=" + Short(Str(r?["computed_digest"])) + " · registry_match=" + Str(r?["registry_match"]);
        LockStatusText.Text = (ok ? "校验通过（pass）" : "校验未通过（fail-closed：缺件/同版本异内容/篡改均不改锁、不回退最新）")
            + " · digest_match=" + Str(r?["digest_match"]) + " normalized=" + Str(r?["normalized"]) + " catalog=" + Str(r?["catalog_checked"]) + " content=" + Str(r?["content_checked"]);
        FillLockIssues(r);
    }

    private void OnLockChangeLatest(object sender, RoutedEventArgs e)
    {
        ClearLock();
        var svc = _svc.Orders;
        if (svc is null || string.IsNullOrWhiteSpace(_reproOrderId)) { LockStatusText.Text = "核心/订单尚未就绪：" + (_svc.Error ?? "请先载入订单"); return; }
        var reason = (LockReasonBox.Text ?? "").Trim();
        var confirm = LockConfirmCheck.IsChecked == true;
        var res = svc.LockChangeLatest(_reproOrderId, reason, "ui", confirm);
        if (!res.Ok) { LockStatusText.Text = "换锁被拒绝/失败：" + (res.Error?.Code ?? "") + " · " + (res.Error?.Message ?? "") + " · fix: " + (res.Error?.Fix ?? ""); return; }
        var rec = res.Result as JsonObject;
        var diff = rec?["diff"] as JsonObject;
        LockDigestText.Text = "old_lock_digest=" + Str(rec?["old_lock_digest"]) + " · new_lock_digest=" + Str(rec?["new_lock_digest"]);
        LockStatusText.Text = "显式换锁已记录（lock revision " + Number(rec?["change_revision"]) + "）· by=" + Str(rec?["by"]) + " · reason=" + Str(rec?["reason"])
            + " · 旧锁保留；下一次 run 用新锁；请重新 preflight（dry-run / can-build）。";
        var changed = diff?["changed"] as JsonArray;
        if (changed is not null)
            foreach (var c in changed.OfType<JsonObject>())
            {
                var incompatible = c["incompatible"]?.GetValue<bool>() == true;
                LockUpgradesList.Items.Add((incompatible ? "[不相容 · " : "[兼容 · ") + Str(c["semver_relation"]) + "] "
                    + Str(c["kind"]) + ":" + Str(c["id"]) + " " + Str(c["before"]?["version"]) + " → " + Str(c["after"]?["version"]) + " · " + Str(c["before"]?["digest"]) + " → " + Str(c["after"]?["digest"]));
            }
        if (changed is null || changed.Count == 0) LockUpgradesList.Items.Add("（无包差异）");
    }

}
