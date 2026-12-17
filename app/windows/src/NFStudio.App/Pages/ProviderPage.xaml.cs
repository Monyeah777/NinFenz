using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-50 供应商能力卡 / 模型无关路由 Studio 页（静态面）：经 ProviderService 调同一核心 op
/// provider-card-list/show/validate/save、route-plan/save/show/list/verify、provider-needs-attach。
/// 页面展示：能力卡（LOCAL/ONLINE、capabilities、context_limit、cost、privacy_level、offline、limits、stats、provider_digest）、
/// 路由候选表（全列 local+online、eligible、chosen、score、met、missing 缺项、why）、chosen/null、
/// 缺项原因（缺能力/上下文不足/隐私不足/不能离线/超成本/不可用）、plan_digest/catalog/stale 复核。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记）。
/// </summary>
public sealed partial class ProviderPage : Page
{
    private readonly List<JsonObject> _providers = new();
    private readonly List<JsonObject> _candidates = new();
    private readonly List<JsonObject> _plans = new();

    public ProviderPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    private static string Arr(JsonNode? n)
    {
        if (n is not JsonArray a) return "[]";
        return "[" + string.Join(", ", a.Select(x => S(x))) + "]";
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Providers?.Root ?? "(未就绪)") +
            " · provider-card-list/show/validate、route-plan/show/list/verify 只读不写；provider-card-save / route-save / provider-needs-attach 是写 op（fs_write + capability edit + consent；attach-needs 还要 confirm+reason）；不联网、不调用真实 provider；换 provider 不改 task/recipe 做法或摘要";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnProviderIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }
    }

    private void OnNeedsKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnPlan(sender, e); e.Handled = true; }
    }

    private void OnPlanIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShowPlan(sender, e); e.Handled = true; }
    }

    private void ClearOutputs()
    {
        ErrorText.Text = "";
        ProviderSummaryText.Text = "";
        CardSummaryText.Text = "";
        LocalOnlineText.Text = "";
        ChosenText.Text = "";
        PlanDigestText.Text = "";
        CandidateDetailText.Text = "";
        VerifyText.Text = "";
        AttachSummaryText.Text = "";
        CandidateList.Items.Clear();
        _candidates.Clear();
        MissingList.Items.Clear();
        InvalidList.Items.Clear();
        PlanList.Items.Clear();
        _plans.Clear();
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        ClearOutputs();
        HelpText.Visibility = Visibility.Collapsed;
    }

    private void RenderCard(JsonObject c, bool prefix = false)
    {
        var cost = c["cost"] as JsonObject;
        var stats = c["stats"] as JsonObject;
        var kind = S(c["kind"]).ToUpperInvariant();
        CardSummaryText.Text =
            (prefix ? "[" + kind + "] " : "") + "provider 能力卡 " + S(c["id"]) + " · " + S(c["name"]) +
            " · kind=" + S(c["kind"]) + "（" + (kind == "LOCAL" ? "本地" : "在线") + "）· version=" + S(c["version"]) +
            "\n  provider_digest=" + S(c["provider_digest"]) +
            "\n  capabilities=" + Arr(c["capabilities"]) + " · context_limit=" + S(c["context_limit"]) + " tokens" +
            "\n  cost=" + S(cost?["amount"]) + " " + S(cost?["unit"]) + " · privacy_level=" + S(c["privacy_level"]) +
            " · offline=" + S(c["offline"]) + " · availability=" + S(c["availability"]) +
            "\n  limits=" + Arr(c["limits"]) +
            "\n  stats={\"latency_ms_p50\":" + S(stats?["latency_ms_p50"]) +
            ",\"throughput_tokens_per_second\":" + S(stats?["throughput_tokens_per_second"]) +
            ",\"max_output_tokens\":" + S(stats?["max_output_tokens"]) + "}";
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.Providers is null) { ErrorText.Text = "能力卡服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Providers.List();
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        ProviderList.Items.Clear();
        _providers.Clear();
        if (r["providers"] is JsonArray pa)
        {
            foreach (var node in pa)
            {
                if (node is not JsonObject p) continue;
                _providers.Add(p);
                var cost = p["cost"] as JsonObject;
                ProviderList.Items.Add("[" + S(p["kind"]).ToUpperInvariant() + "] " + S(p["id"]) + " · " + S(p["name"]) +
                    " · v" + S(p["version"]) + " · caps=" + Arr(p["capabilities"]) + " · ctx=" + S(p["context_limit"]) +
                    " · cost=" + S(cost?["amount"]) + " " + S(cost?["unit"]) + " · privacy=" + S(p["privacy_level"]) +
                    " · offline=" + S(p["offline"]) + " · availability=" + S(p["availability"]) +
                    " · digest=" + S(p["provider_digest"]));
            }
        }
        var lines = new List<string>
        {
            "provider 能力卡共 " + S(r["count"]) + " 张（local=" + S(r["local_count"]) + " / online=" + S(r["online_count"]) +
            "）· invalid=" + ((r["invalid"] as JsonArray)?.Count ?? 0) + " · list_digest=" + S(r["list_digest"])
        };
        if (r["invalid"] is JsonArray ia)
        {
            foreach (var node in ia)
            {
                if (node is not JsonObject i) continue;
                var msg = "[INVALID] " + S(i["provider_id"]) + " · " + S(i["path"]) + " · " + S(i["code"]) + ": " + S(i["message"]) + " · fix: " + S(i["fix"]);
                lines.Add(msg);
                InvalidList.Items.Add(msg);
            }
        }
        ProviderSummaryText.Text = string.Join("\n", lines);
    }

    private void OnProviderSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = ProviderList.SelectedIndex;
        if (idx >= 0 && idx < _providers.Count) ProviderIdBox.Text = S(_providers[idx]["id"]);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.Providers is null) { ErrorText.Text = "能力卡服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        var res = AppServices.Providers.Show(ProviderIdBox.Text);
        if (res.Error is not null || res.Result is not JsonObject c) { ErrorText.Text = Err(res); CardSummaryText.Text = "查看失败（能力卡不存在或被改）"; return; }
        RenderCard(c);
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (AppServices.Providers is null) { ErrorText.Text = "能力卡服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        var json = CardJsonBox.Text.Trim();
        var res = json.Length > 0 ? AppServices.Providers.Validate(json, null) : AppServices.Providers.Validate(null, ProviderIdBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>
        {
            "能力卡校验 ok=" + S(r["ok"]) + " · source=" + S(r["source"]) + " · provider_digest=" + S(r["provider_digest"]) +
            " · validate_digest=" + S(r["validate_digest"])
        };
        if (r["card"] is JsonObject card) { RenderCard(card); }
        if (r["issues"] is JsonArray ia)
        {
            foreach (var node in ia)
            {
                if (node is not JsonObject i) continue;
                lines.Add("[" + S(i["severity"]) + "] " + S(i["code"]) + " @ " + S(i["path"]) + ": " + S(i["message"]) + " · fix: " + S(i["fix"]));
            }
        }
        ProviderSummaryText.Text = string.Join("\n", lines);
    }

    private void OnSaveCard(object sender, RoutedEventArgs e)
    {
        if (AppServices.Providers is null) { ErrorText.Text = "能力卡服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        if (CardJsonBox.Text.Trim().Length == 0) { ErrorText.Text = "请先在能力卡 JSON 输入框填写 nf-provider-capability/1 能力卡"; return; }
        var res = AppServices.Providers.SaveCard(CardJsonBox.Text);
        if (res.Error is not null || res.Result is not JsonObject c) { ErrorText.Text = Err(res); return; }
        RenderCard(c);
        ProviderSummaryText.Text = "能力卡已保存：<root>/provider-cards/" + S(c["id"]) + ".json · provider_digest=" + S(c["provider_digest"]) +
            " · 同 id 改卡会生成新 digest（旧 route plan 复核→stale）；用 provider-card-list 刷新。";
    }

    private void RenderPlan(JsonObject r)
    {
        LocalOnlineText.Text = "候选 " + S(r["candidate_count"]) + "（LOCAL " + S(r["local_count"]) + " / ONLINE " + S(r["online_count"]) +
            "）· 合格 eligible=" + S(r["eligible_count"]) + " · routable=" + S(r["routable"]) + " · blocked=" + S(r["blocked"]) +
            " · 全部本地与在线 provider 都列在候选表（不合格也列出）";
        var chosen = r["chosen"] as JsonObject;
        ChosenText.Text = chosen is null
            ? "chosen = null（没有 provider 被选中；不静默 fallback；原因见缺项/无效卡：" + S(r["summary"]) + "）"
            : "chosen = " + S(chosen["provider_id"]) + " · " + S(chosen["name"]) + " · [" + S(chosen["kind"]).ToUpperInvariant() +
              "] · score=" + S(chosen["score"]) + " · provider_digest=" + S(chosen["provider_digest"]);
        PlanDigestText.Text = "route plan " + S(r["id"]) + " · plan_digest=" + S(r["plan_digest"]) + " · scoring=" + S(r["scoring"]) +
            " · catalog_digest=" + S(r["catalog_digest"]) + " · needs_digest=" + S(r["needs_digest"]) +
            "\n  source=" + (r["source"]?.ToJsonString() ?? "{}") + "\n  needs=" + (r["needs"]?.ToJsonString() ?? "{}") +
            "\n  summary: " + S(r["summary"]);
        CandidateList.Items.Clear();
        MissingList.Items.Clear();
        InvalidList.Items.Clear();
        _candidates.Clear();
        if (r["candidates"] is JsonArray ca)
        {
            foreach (var node in ca)
            {
                if (node is not JsonObject c) continue;
                _candidates.Add(c);
                var cost = c["cost"] as JsonObject;
                var kind = S(c["kind"]).ToUpperInvariant();
                CandidateList.Items.Add("[" + kind + "] " + S(c["provider_id"]) + " · " + S(c["name"]) +
                    " · eligible=" + S(c["eligible"]) + " · chosen=" + S(c["chosen"]) + " · score=" + S(c["score"]) +
                    " · caps=" + Arr(c["capabilities"]) + " · ctx=" + S(c["context_limit"]) + " · cost=" + S(cost?["amount"]) +
                    " · privacy=" + S(c["privacy_level"]) + " · offline=" + S(c["offline"]) + " · availability=" + S(c["availability"]));
                if (c["missing"] is JsonArray ma)
                {
                    foreach (var mn in ma)
                    {
                        if (mn is not JsonObject m) continue;
                        MissingList.Items.Add("MISSING " + S(c["provider_id"]) + " [" + kind + "]" +
                            " · need=" + S(m["need"]) + " value=" + S(m["value"]) + " required=" + S(m["required"]) +
                            " actual=" + S(m["actual"]) + " · " + S(m["message"]));
                    }
                }
            }
        }
        if (CandidateList.Items.Count == 0) CandidateList.Items.Add("（无 provider 能力卡；先用 provider-card-save 保存本地/在线能力卡）");
        if (MissingList.Items.Count == 0) MissingList.Items.Add("（无缺项：候选满足全部 needs，或没有候选）");
        if (r["invalid_providers"] is JsonArray ia)
        {
            foreach (var node in ia)
            {
                if (node is not JsonObject i) continue;
                InvalidList.Items.Add("[INVALID] " + S(i["provider_id"]) + " · " + S(i["path"]) + " · " + S(i["code"]) + ": " +
                    S(i["message"]) + " · fix: " + S(i["fix"]));
            }
        }
        if (CandidateList.Items.Count > 0 && _candidates.Count > 0) CandidateList.SelectedIndex = 0;
        else CandidateDetailText.Text = "";
    }

    private void OnPlan(object sender, RoutedEventArgs e)
    {
        if (AppServices.Providers is null) { ErrorText.Text = "能力卡服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (NeedsBox.Text.Trim().Length == 0 && RequestBox.Text.Trim().Length == 0)
        {
            ErrorText.Text = "请填 needs JSON（required_capabilities/min_context_tokens/min_privacy_level/requires_offline/max_cost），或 nf-routing-request/1 JSON";
            return;
        }
        var res = NeedsBox.Text.Trim().Length > 0
            ? AppServices.Providers.Plan(NeedsBox.Text)
            : AppServices.Providers.PlanFromRequest(RequestBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        RenderPlan(r);
        if (PlanIdBox.Text.Trim().Length == 0) PlanIdBox.Text = S(r["id"]);
    }

    private void OnSavePlan(object sender, RoutedEventArgs e)
    {
        if (AppServices.Providers is null) { ErrorText.Text = "能力卡服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        if (NeedsBox.Text.Trim().Length == 0) { ErrorText.Text = "保存路线计划需要 needs JSON（NeedsBox）"; return; }
        var res = AppServices.Providers.SavePlan(NeedsBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        RenderPlan(r);
        AttachSummaryText.Text = "路线计划已保存：<root>/route-plans/" + S(r["id"]) + ".json（同 id 同 digest 幂等；被改拒覆盖）";
        PlanIdBox.Text = S(r["id"]);
    }

    private void OnShowPlan(object sender, RoutedEventArgs e)
    {
        if (AppServices.Providers is null) { ErrorText.Text = "能力卡服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        if (PlanIdBox.Text.Trim().Length == 0) { ErrorText.Text = "请填 plan_id（rp_…）或先计算/列出计划"; return; }
        var res = AppServices.Providers.ShowPlan(PlanIdBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        RenderPlan(r);
    }

    private void OnListPlans(object sender, RoutedEventArgs e)
    {
        if (AppServices.Providers is null) { ErrorText.Text = "能力卡服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        var res = AppServices.Providers.ListPlans();
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        PlanList.Items.Clear();
        _plans.Clear();
        if (r["plans"] is JsonArray pa)
        {
            foreach (var node in pa)
            {
                if (node is not JsonObject p) continue;
                _plans.Add(p);
                PlanList.Items.Add(S(p["id"]) + " · plan_digest=" + S(p["plan_digest"]) + " · chosen=" + (p["chosen_provider_id"] is null ? "null" : S(p["chosen_provider_id"])) +
                    " · candidates=" + S(p["candidate_count"]) + " · eligible=" + S(p["eligible_count"]) +
                    " · routable=" + S(p["routable"]) + " · blocked=" + S(p["blocked"]) + " · needs_digest=" + S(p["needs_digest"]));
            }
        }
        VerifyText.Text = "路线计划 " + S(r["count"]) + " 个 · invalid " + ((r["invalid"] as JsonArray)?.Count ?? 0) + " · list_digest=" + S(r["list_digest"]);
        if (r["invalid"] is JsonArray ia)
        {
            foreach (var node in ia)
            {
                if (node is not JsonObject i) continue;
                InvalidList.Items.Add("[INVALID] " + S(i["path"]) + " · " + S(i["code"]) + ": " + S(i["message"]) + " · fix: " + S(i["fix"]));
            }
        }
    }

    private void OnPlanSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = PlanList.SelectedIndex;
        if (idx >= 0 && idx < _plans.Count) PlanIdBox.Text = S(_plans[idx]["id"]);
    }

    private void OnCandidateSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = CandidateList.SelectedIndex;
        if (idx < 0 || idx >= _candidates.Count) { CandidateDetailText.Text = ""; return; }
        var c = _candidates[idx];
        var lines = new List<string>
        {
            "[" + S(c["kind"]).ToUpperInvariant() + "] " + S(c["provider_id"]) + " · eligible=" + S(c["eligible"]) + " · chosen=" + S(c["chosen"]) +
            " · score=" + S(c["score"]) + " · provider_digest=" + S(c["provider_digest"]),
            "  why: " + S(c["why"]),
            "  capabilities=" + Arr(c["capabilities"]) + " · context_limit=" + S(c["context_limit"]) + " · privacy_level=" + S(c["privacy_level"]) +
            " · offline=" + S(c["offline"]) + " · availability=" + S(c["availability"]),
            "  limits=" + Arr(c["limits"]),
            "  met:",
        };
        if (c["met"] is JsonArray ma)
        {
            foreach (var node in ma)
            {
                if (node is not JsonObject m) continue;
                lines.Add("    OK need=" + S(m["need"]) + " value=" + S(m["value"]) + " required=" + S(m["required"]) + " actual=" + S(m["actual"]));
            }
        }
        lines.Add("  missing:");
        if (c["missing"] is JsonArray ms)
        {
            foreach (var node in ms)
            {
                if (node is not JsonObject m) continue;
                lines.Add("    MISSING need=" + S(m["need"]) + " value=" + S(m["value"]) + " required=" + S(m["required"]) + " actual=" + S(m["actual"]) + " · " + S(m["message"]));
            }
        }
        CandidateDetailText.Text = string.Join("\n", lines);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.Providers is null) { ErrorText.Text = "能力卡服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        var json = PlanJsonBox.Text.Trim();
        var res = json.Length > 0 ? AppServices.Providers.Verify(null, json) : AppServices.Providers.Verify(PlanIdBox.Text, null);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>
        {
            "复核 ok=" + S(r["ok"]) + " · source=" + S(r["source"]) + " · plan_id=" + S(r["plan_id"]) +
            "\n  plan_digest=" + S(r["plan_digest"]) + " · recomputed_plan_digest=" + S(r["recomputed_plan_digest"]) +
            "\n  current_catalog_digest=" + S(r["current_catalog_digest"]) + " · stale=" + S(r["stale"]) + " · verify_digest=" + S(r["verify_digest"])
        };
        if (r["issues"] is JsonArray ia)
        {
            foreach (var node in ia)
            {
                if (node is not JsonObject i) continue;
                lines.Add("[" + S(i["severity"]) + "] " + S(i["code"]) + " @ " + S(i["path"]) + ": " + S(i["message"]) + " · fix: " + S(i["fix"]));
            }
        }
        VerifyText.Text = string.Join("\n", lines);
    }

    private void OnAttach(object sender, RoutedEventArgs e)
    {
        if (AppServices.Providers is null) { ErrorText.Text = "能力卡服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        AttachSummaryText.Text = "";
        var tid = TaskIdBox.Text.Trim();
        var rp = RecipePathBox.Text.Trim();
        if (tid.Length == 0 && rp.Length == 0) { ErrorText.Text = "挂接 needs 需要 task_id（st_…）或 recipe_path（root 内相对路径）"; return; }
        if (NeedsBox.Text.Trim().Length == 0) { ErrorText.Text = "挂接 needs 需要 needs JSON（NeedsBox 只含能力/上下文/隐私/离线/成本）"; return; }
        var target = tid.Length > 0 ? "task" : "recipe";
        var res = AppServices.Providers.AttachNeeds(target, tid.Length > 0 ? tid : null, tid.Length > 0 ? null : rp,
            NeedsBox.Text, ConfirmCheck.IsChecked == true, ReasonBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        AttachSummaryText.Text = "provider_needs 已挂接：target=" + S(r["target_kind"]) + " " + S(r["previous_target_id"]) + " -> " + S(r["target_id"]) +
            " · already=" + S(r["already"]) + " · changed=" + S(r["changed"]) +
            "\n  provider_needs=" + (r["provider_needs"]?.ToJsonString() ?? "{}") +
            "\n  needs_digest=" + S(r["needs_digest"]) + " · target_path=" + S(r["target_path"]) + " · target_digest=" + S(r["target_digest"]) +
            "\n  receipt_digest=" + S(r["receipt_digest"]) + " · by=" + S(r["by"]) + " at=" + S(r["at"]) + " reason=" + S(r["reason"]) +
            "\n  换 provider 不改 provider_needs / task 合同摘要 / recipe 做法；更新能力卡后请重新 route plan。";
        if (S(r["target_kind"]) == "task" && S(r["target_id"]) != S(r["previous_target_id"])) TaskIdBox.Text = S(r["target_id"]);
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        VerifyText.Text = "口径：隐私顺序 public<organization<private<local_only；eligible=missing 为空；missing 逐项 need/value/required/actual/message；score=100+privacy_rank*10+(offline?10)+(local?10)+min(20,floor((context_limit-min_context_tokens)/1024))-min(20,cost.amount)-(degraded?5)；chosen=eligible 中 score 降序→cost 升序→context_limit 降序→provider_id 升序第一；无合格→chosen=null 不静默 fallback；无效卡→blocked=true chosen=null；plan_digest 不含 id/source/plan_digest；catalog_digest 覆盖每次 provider_id+provider_digest。";
    }
}
