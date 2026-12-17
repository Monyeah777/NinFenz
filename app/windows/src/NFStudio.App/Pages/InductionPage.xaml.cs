using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

public sealed partial class InductionPage : Page
{
    private JsonObject? _draft;
    private readonly List<JsonObject> _cands = new();
    private string _indId = "";
    private string _lastDigest = "";

    public InductionPage()
    {
        InitializeComponent();
        foreach (var x in new[] { "text", "list", "table", "code", "json" }) KindBox.Items.Add(x);
        KindBox.SelectedIndex = 0;
    }

    private static string S(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return node.ToJsonString(); }
    }

    private static string Err(CoreResponse r) =>
        (r.Error?.Code ?? "") + " · " + (r.Error?.Message ?? "") + " · fix: " + (r.Error?.Fix ?? "");

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Inductions?.Root ?? "(未就绪)") + " · 草案在 inductions/；apply 只写新 recipe/spec/template/graph（新 id），不覆盖旧对象";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnStart(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Inductions;
        if (svc is null) { DraftStatusText.Text = "核心尚未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var paths = (SamplesBox.Text ?? "").Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        if (paths.Length == 0) { DraftStatusText.Text = "start 需要至少一份样张文件（每行一个 .md 或 nf-sdir/1 .json）"; return; }
        var res = svc.Start(paths, (TitleBox.Text ?? "").Trim());
        if (!res.Ok) { DraftStatusText.Text = "载入/起步失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        DraftStatusText.Text = "已打开反推草案（state=" + S(_draft?["state"]) + "）· 候选 " + _cands.Count + " 条；请逐条接受/修改/丢弃后 check";
    }

    private void SetDraft(JsonObject? d)
    {
        _draft = d;
        if (d is null) return;
        _indId = S(d["id"]);
        DigestText.Text = "induction_id=" + _indId + " · state=" + S(d["state"]) + " · induction_digest=" + S(d["induction_digest"]);
        CandidatesList.Items.Clear();
        _cands.Clear();
        if (d["candidates"] is JsonArray arr)
        {
            foreach (var n in arr)
            {
                if (n is not JsonObject c) continue;
                _cands.Add((JsonObject)c.DeepClone());
                var ev = c["evidence"] is JsonArray ea
                    ? string.Join(",", ea.OfType<JsonObject>().Select(x => S(x["sid"])).Distinct().OrderBy(x => x))
                    : "";
                var orig = c["original_proposal"] is null ? "" : " (edited)";
                var prop = c["proposal"] is JsonObject po ? po.ToJsonString() : "";
                if (prop.Length > 70) prop = prop[..70] + "…";
                CandidatesList.Items.Add(S(c["kind"]) + " · " + S(c["cid"]) + " · " + S(c["status"]) + " · support=" + S(c["support"]) + " · coverage=" + S(c["coverage"]) + " · evidence=" + ev + orig + " · " + prop);
            }
        }
        if (_cands.Count > 0 && CandidatesList.SelectedIndex < 0) CandidatesList.SelectedIndex = 0;
        UpdateDetail();
    }

    private JsonObject? SelectedCandidate()
    {
        var idx = CandidatesList.SelectedIndex;
        if (idx < 0 || idx >= _cands.Count) return null;
        return _cands[idx];
    }

    private void OnCandidateSelected(object sender, SelectionChangedEventArgs e) => UpdateDetail();

    private void UpdateDetail()
    {
        var c = SelectedCandidate();
        if (c is null)
        {
            CandidateDetailText.Text = "先点①载入样张生成候选，再选一条候选";
            EvidenceText.Text = "";
            return;
        }
        var p = c["proposal"] as JsonObject ?? new JsonObject();
        CandidateDetailText.Text = "选中 " + S(c["kind"]) + " 候选 " + S(c["cid"]) + " · status=" + S(c["status"]) +
            " · support=" + S(c["support"]) + " / coverage=" + S(c["coverage"]) + " · 候选不是事实，接受/修改才进最终做法";
        var ev = new List<string>();
        if (c["evidence"] is JsonArray ea)
            foreach (var n in ea) if (n is JsonObject e)
                ev.Add(S(e["sid"]) + " @ " + S(e["path"]) + (S(e["quote"]).Length > 0 ? " 引文：" + S(e["quote"]) : ""));
        EvidenceText.Text = "证据（来源样例 + 块路径）：" + string.Join(" | ", ev) +
            (c["diff"] is JsonArray da && da.Count > 0 ? " · diff=" + da.ToJsonString() : "") +
            (c["original_proposal"] is JsonObject op ? " · 原提案=" + op.ToJsonString() : "");
        ProposalEditBox.Text = p.ToJsonString();
        NameBox.Text = S(p["name"]).Length > 0 ? S(p["name"]) : S(p["label"]);
        if (S(p["kind"]).Length > 0)
        {
            var ki = KindBox.Items.IndexOf(S(p["kind"]));
            if (ki >= 0) KindBox.SelectedIndex = ki;
        }
        RequiredCheck.IsChecked = p["required"] is not null && S(p["required"]) == "true";
        ExamplesBox.Text = p["examples"] is JsonArray ex ? ex.ToJsonString() : "";
        LabelBox.Text = S(p["label"]);
        LevelBox.Text = S(p["level"]);
    }

    private void OnAccept(object sender, RoutedEventArgs e) => Decide("accept");

    private void OnReject(object sender, RoutedEventArgs e) => Decide("reject");

    private void Decide(string action)
    {
        var svc = AppServices.Inductions;
        if (svc is null || _indId.Length == 0) { DecideStatusText.Text = "先载入样张生成候选"; return; }
        var c = SelectedCandidate();
        if (c is null) { DecideStatusText.Text = "先选一条候选"; return; }
        var cid = S(c["cid"]);
        var res = action == "accept" ? svc.Accept(_indId, cid) : svc.Reject(_indId, cid);
        if (!res.Ok) { DecideStatusText.Text = action + " 失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        DecideStatusText.Text = "已" + (action == "accept" ? "接受" : "丢弃") + " " + cid + "；改过候选后请重新 check（同形/摘要会重算）。";
    }

    private void OnEdit(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Inductions;
        if (svc is null || _indId.Length == 0) { DecideStatusText.Text = "先载入样张生成候选"; return; }
        var c = SelectedCandidate();
        if (c is null) { DecideStatusText.Text = "先选一条候选"; return; }
        var cid = S(c["cid"]);
        JsonObject? p;
        try { p = JsonNode.Parse(ProposalEditBox.Text ?? "") as JsonObject; }
        catch (Exception ex) { DecideStatusText.Text = "proposal 不是合法 JSON：" + ex.Message; return; }
        if (p is null) { DecideStatusText.Text = "proposal 必须是 JSON object"; return; }
        var kind = S(c["kind"]);
        if (kind == "slot")
        {
            var nm = (NameBox.Text ?? "").Trim();
            if (nm.Length > 0) p["name"] = nm;
            p["kind"] = KindBox.SelectedItem as string ?? S(p["kind"]);
            p["required"] = RequiredCheck.IsChecked == true;
            var rawEx = (ExamplesBox.Text ?? "").Trim();
            if (rawEx.Length > 0)
            {
                try
                {
                    if (JsonNode.Parse(rawEx) is JsonArray ex) p["examples"] = ex.DeepClone();
                    else { DecideStatusText.Text = "examples 必须是 JSON 字符串数组"; return; }
                }
                catch (Exception ex) { DecideStatusText.Text = "examples 不是合法 JSON：" + ex.Message; return; }
            }
        }
        else if (kind == "structure" && S(p["node"]) == "Header")
        {
            if ((LabelBox.Text ?? "").Trim().Length > 0) p["label"] = LabelBox.Text!.Trim();
            if (int.TryParse((LevelBox.Text ?? "").Trim(), out var lv)) p["level"] = lv;
        }
        var res = svc.Edit(_indId, cid, p);
        if (!res.Ok) { DecideStatusText.Text = "edit 失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        var c2 = _cands.FirstOrDefault(x => S(x["cid"]) == cid);
        DecideStatusText.Text = "已修改 " + cid + " · status=" + S(c2?["status"]) + " · diff=" + (c2?["diff"]?.ToJsonString() ?? "[]");
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Inductions;
        if (svc is null || _indId.Length == 0) { CheckStatusText.Text = "先载入样张生成候选"; return; }
        var res = svc.Check(_indId, FromLibraryCheck.IsChecked == true);
        if (!res.Ok) { CheckStatusText.Text = "check 调用失败：" + Err(res); return; }
        var result = res.Result as JsonObject;
        var report = result?["report"] as JsonObject;
        if (result?["draft"] is JsonObject upd) SetDraft(upd);
        if (report is null) { CheckStatusText.Text = "check 未返回 report"; return; }
        _lastDigest = S(report["induction_digest"]);
        var sc = report["shape_check"] as JsonObject;
        CheckStatusText.Text = "verdict=" + S(report["verdict"]) + " · ok=" + S(report["ok"]) + " · state=" + S(report["state"]) +
            " · induction_digest=" + _lastDigest +
            " · 空输入同形 same_shape=" + S(sc?["same_shape"]) + " · same_text=" + S(sc?["same_text"]) + "（同形≠同文）";
        var sk = S(sc?["skeleton_markdown"]);
        var inst = new List<string>();
        if (sc?["instance_checks"] is JsonArray ia)
            foreach (var n in ia) if (n is JsonObject ic) inst.Add(S(ic["sid"]) + ":" + S(ic["same_shape"]));
        ShapePreviewText.Text = "空/占位输入生成骨架（不是最终成品）：\n" + sk + "\n样例实例回放同形：" + string.Join(" ", inst);
        IssuesList.Items.Clear();
        if (report["issues"] is JsonArray issues)
            foreach (var n in issues) if (n is JsonObject it)
                IssuesList.Items.Add(S(it["code"]) + " · " + S(it["path"]) + " · " + S(it["message"]) + " · fix: " + S(it["fix"]));
        if (IssuesList.Items.Count == 0) IssuesList.Items.Add("（无问题）");
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Inductions;
        if (svc is null || _indId.Length == 0) { ApplyStatusText.Text = "先载入样张生成候选"; return; }
        if (ConfirmApplyCheck.IsChecked != true) { ApplyStatusText.Text = "请先勾选「我确认…」——未确认不写库（NF-IND-009）"; return; }
        var res = svc.Apply(_indId, _lastDigest.Length > 0 ? _lastDigest : null, confirm: true);
        if (!res.Ok) { ApplyStatusText.Text = "apply 被拒：" + Err(res); return; }
        var r = res.Result as JsonObject;
        ApplyStatusText.Text = "已入库新做法：recipe=" + S(r?["recipe"]?["id"]) + " · template=" + S(r?["template"]?["id"]) +
            " · spec=" + S(r?["spec"]?["id"]) + " · induction_digest=" + S(r?["induction_digest"]) +
            " · already_applied=" + S(r?["already_applied"]);
        AppliedText.Text = "新对象：" + S(r?["recipe"]?["path"]) + " · " + S(r?["spec"]?["path"]) + " · " + S(r?["template"]?["path"]) +
            " · " + S(r?["graph"]?["path"]) + "\n下一单：recipe start " + S(r?["recipe"]?["id"]) + " --spec " + S(r?["spec"]?["path"]) +
            " · 做法卡：recipe card " + S(r?["recipe"]?["id"]);
        if (r?["draft"] is JsonObject ap) SetDraft(ap);
    }
}
