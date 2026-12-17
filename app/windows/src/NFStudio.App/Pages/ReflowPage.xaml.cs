using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

public sealed partial class ReflowPage : Page
{
    private JsonObject? _draft;
    private readonly List<JsonObject> _blocks = new();
    private string _reflowId = "";
    private string _lastDigest = "";

    public ReflowPage()
    {
        InitializeComponent();
        foreach (var x in new[] { "slot", "fixed", "asset", "rule", "omit" }) RoleBox.Items.Add(x);
        RoleBox.SelectedIndex = 0;
        foreach (var x in new[] { "text", "list", "table", "code", "json" }) SlotKindBox.Items.Add(x);
        SlotKindBox.SelectedIndex = 0;
        foreach (var x in new[] { "text", "file", "image", "fragment", "quote" }) AssetKindBox.Items.Add(x);
        AssetKindBox.SelectedIndex = 0;
        foreach (var x in new[] { "slot_constraint", "slot_acceptance", "spec_acceptance" }) LandingBox.Items.Add(x);
        LandingBox.SelectedIndex = 0;
        foreach (var x in new[] { "non_empty", "min_chars", "max_chars", "max_tokens", "pattern", "starts_with", "ends_with" }) ConstraintOpBox.Items.Add(x);
        ConstraintOpBox.SelectedIndex = 0;
        foreach (var x in new[] { "error", "warn" }) SeverityBox.Items.Add(x);
        SeverityBox.SelectedIndex = 0;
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
        RootText.Text = "数据根：" + (AppServices.Reflows?.Root ?? "(未就绪)") + " · 回槽草案/块快照/新对象都写在这里，不覆盖旧对象";
        var oid = e.Parameter as string ?? "";
        if (!string.IsNullOrWhiteSpace(oid))
        {
            OrderIdBox.Text = oid;
            OnStart(this, new RoutedEventArgs());
        }
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnStart(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Reflows;
        if (svc is null) { SourceStatusText.Text = "核心尚未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var orderId = (OrderIdBox.Text ?? "").Trim();
        var res = svc.Start(orderId, string.IsNullOrWhiteSpace(RunBox.Text) ? "latest" : RunBox.Text.Trim(),
            string.IsNullOrWhiteSpace(SdirBox.Text) ? null : SdirBox.Text.Trim());
        if (!res.Ok) { SourceStatusText.Text = "载入/起步失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        var blocks = _draft?["source"]?["blocks"] as JsonArray;
        SourceStatusText.Text = "已打开回槽草案（state=" + S(_draft?["state"]) + "）· 源块 " + (blocks?.Count ?? 0) + " 个 · 逐块定角色，每块恰好一次决定";
    }

    private void SetDraft(JsonObject? d)
    {
        _draft = d;
        if (d is null) return;
        _reflowId = S(d["id"]);
        ReflowDigestText.Text = "reflow_id=" + _reflowId + " · state=" + S(d["state"]) + " · reflow_digest=" + S(d["reflow_digest"]) +
            " · replay.matched=" + S(d["replay"]?["matched"]);
        BlocksList.Items.Clear();
        _blocks.Clear();
        if (d["source"]?["blocks"] is JsonArray arr)
        {
            foreach (var n in arr)
            {
                if (n is not JsonObject b) continue;
                _blocks.Add((JsonObject)b.DeepClone());
                var anc = b["anchor"] as JsonObject;
                var where = anc is null ? "未锚定" : ("@" + S(anc["start"]) + ".." + S(anc["end"]));
                var txt = S(b["text"]);
                if (txt.Length > 32) txt = txt[..32] + "…";
                BlocksList.Items.Add(S(b["block_id"]) + " · " + S(b["block_type"]) + " · " + where + " · " + txt);
            }
        }
        DecisionsList.Items.Clear();
        if (d["decisions"] is JsonArray ds)
        {
            foreach (var n in ds)
            {
                if (n is not JsonObject dd) continue;
                var sel = dd["selector"] as JsonObject;
                var extra = "";
                if (S(dd["role"]) == "slot") extra = " " + S(dd["slot"]?["slot_id"]) + "=" + S(dd["slot"]?["name"]);
                else if (S(dd["role"]) == "asset") extra = " " + S(dd["asset"]?["id"]);
                else if (S(dd["role"]) == "rule") extra = " " + S(dd["rule"]?["landing"]) + " applies_to=" + S(dd["rule"]?["applies_to"]);
                else if (S(dd["role"]) == "omit") extra = " reason=" + S(dd["reason"]);
                DecisionsList.Items.Add(S(dd["id"]) + " · " + S(dd["role"]) + " · block=" + S(sel?["block_id"]) + extra);
            }
        }
        if (_blocks.Count > 0 && BlocksList.SelectedIndex < 0) BlocksList.SelectedIndex = 0;
        UpdateSelectedBlockInfo();
    }

    private JsonObject? SelectedBlock()
    {
        var idx = BlocksList.SelectedIndex;
        if (idx < 0 || idx >= _blocks.Count) return null;
        return _blocks[idx];
    }

    private void OnBlockSelected(object sender, SelectionChangedEventArgs e) => UpdateSelectedBlockInfo();

    private void UpdateSelectedBlockInfo()
    {
        var b = SelectedBlock();
        if (b is null) { BlockDetailText.Text = "先选一个源块（列表为空时先点①载入交付物）"; SourceAddressText.Text = ""; return; }
        BlockDetailText.Text = "选中 " + S(b["block_id"]) + " [" + S(b["block_type"]) + "] block_hash=" + S(b["block_hash"]) +
            " text_digest=" + S(b["text_digest"]) + " · text=" + S(b["text"]);
        var src = _draft?["source"] as JsonObject;
        var oid = S(src?["order_ref"]?["order_id"]);
        var rev = S(src?["order_ref"]?["revision"]);
        var runTail = S(src?["run_ref"]?["run_dir"]).Split('/').Last();
        var docId = S(src?["document_id"]);
        SourceAddressText.Text = "来源地址（V6-07）：nf://order/" + oid + "@" + rev + " · nf://order/" + oid + "@" + rev + "/run/" + runTail +
            " · nf://document/" + docId + "/block/" + S(b["block_id"]);
    }

    private JsonObject? BuildDecision()
    {
        var b = SelectedBlock();
        if (b is null) { DecideStatusText.Text = "先选一个源块"; return null; }
        var role = RoleBox.SelectedItem as string ?? "";
        var bid = S(b["block_id"]);
        JsonObject selector;
        if (!string.IsNullOrWhiteSpace(RangeStartBox.Text) || !string.IsNullOrWhiteSpace(RangeEndBox.Text))
        {
            if (!int.TryParse((RangeStartBox.Text ?? "").Trim(), out var rs) || !int.TryParse((RangeEndBox.Text ?? "").Trim(), out var re))
            { DecideStatusText.Text = "范围选区需要同时给整数 start/end（UTF-16）"; return null; }
            selector = new JsonObject { ["kind"] = "range", ["block_id"] = bid, ["start"] = rs, ["end"] = re };
        }
        else selector = new JsonObject { ["kind"] = "block", ["block_id"] = bid };
        var dec = new JsonObject { ["role"] = role, ["selector"] = selector };
        if (role == "slot")
        {
            var slot = new JsonObject { ["name"] = (SlotNameBox.Text ?? "").Trim(), ["kind"] = SlotKindBox.SelectedItem as string ?? "text", ["required"] = SlotRequiredCheck.IsChecked == true };
            var sid = (SlotIdBox.Text ?? "").Trim();
            if (sid.Length > 0) slot["slot_id"] = sid;
            var ex = (SlotExampleBox.Text ?? "").Trim();
            if (ex.Length > 0) slot["example"] = ex;
            var cs = (SlotConstraintsBox.Text ?? "").Trim();
            if (cs.Length > 0)
            {
                try { slot["constraints"] = JsonNode.Parse(cs)?.DeepClone(); }
                catch (Exception ex2) { DecideStatusText.Text = "constraints 不是合法 JSON：" + ex2.Message; return null; }
            }
            dec["slot"] = slot;
        }
        else if (role == "asset")
        {
            var asset = new JsonObject
            {
                ["kind"] = AssetKindBox.SelectedItem as string ?? "text",
                ["name"] = (AssetNameBox.Text ?? "").Trim(),
                ["license"] = LicenseBox.Text ?? "",
                ["source_label"] = SourceLabelBox.Text ?? "",
            };
            dec["asset"] = asset;
        }
        else if (role == "rule")
        {
            var rule = new JsonObject
            {
                ["landing"] = LandingBox.SelectedItem as string ?? "slot_constraint",
                ["applies_to"] = (AppliesToBox.Text ?? "").Trim(),
                ["severity"] = SeverityBox.SelectedItem as string ?? "error",
            };
            var op = ConstraintOpBox.SelectedItem as string ?? "non_empty";
            var raw = (ConstraintValueBox.Text ?? "").Trim();
            if (op != "non_empty" && raw.Length > 0)
            {
                if (int.TryParse(raw, out var iv)) rule["constraint"] = new JsonObject { ["op"] = op, ["value"] = iv };
                else rule["constraint"] = new JsonObject { ["op"] = op, ["value"] = raw };
            }
            else if (op == "non_empty") rule["constraint"] = new JsonObject { ["op"] = op };
            dec["rule"] = rule;
        }
        else if (role == "omit") dec["reason"] = (ReasonBox.Text ?? "").Trim();
        return dec;
    }

    private void OnDecide(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Reflows;
        if (svc is null || _reflowId.Length == 0) { DecideStatusText.Text = "先载入回槽草案"; return; }
        var dec = BuildDecision();
        if (dec is null) return;
        var res = svc.Decide(_reflowId, dec, append: !string.IsNullOrWhiteSpace(RangeStartBox.Text));
        if (!res.Ok) { DecideStatusText.Text = "decide 失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        DecideStatusText.Text = "已记录 " + (RoleBox.SelectedItem as string ?? "") + " 决定；当前共 " + ((_draft?["decisions"] as JsonArray)?.Count ?? 0) + " 条";
    }

    private void OnRemoveDecision(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Reflows;
        if (svc is null || _reflowId.Length == 0) { DecideStatusText.Text = "先载入回槽草案"; return; }
        var b = SelectedBlock();
        if (b is null) { DecideStatusText.Text = "先选一个源块"; return; }
        var res = svc.DecideRemoveBlock(_reflowId, S(b["block_id"]));
        if (!res.Ok) { DecideStatusText.Text = "清除失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        DecideStatusText.Text = "已清除该块决定";
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Reflows;
        if (svc is null || _reflowId.Length == 0) { CheckStatusText.Text = "先载入回槽草案"; return; }
        var res = svc.Check(_reflowId, FromLibraryCheck.IsChecked == true);
        if (!res.Ok) { CheckStatusText.Text = "check 调用失败：" + Err(res); return; }
        var result = res.Result as JsonObject;
        var report = result?["report"] as JsonObject;
        if (result?["reflow"] is JsonObject upd) SetDraft(upd);
        if (report is null) { CheckStatusText.Text = "check 未返回 report"; return; }
        _lastDigest = S(report["reflow_digest"]);
        CheckStatusText.Text = "verdict=" + S(report["verdict"]) + " · ok=" + S(report["ok"]) + " · state=" + S(report["state"]) +
            " · reflow_digest=" + _lastDigest;
        var rp = report["replay"] as JsonObject;
        ReplayText.Text = "回放 compare_rule=" + S(rp?["compare_rule"]) + " matched=" + S(rp?["matched"]) +
            " · expected=" + S(rp?["expected_digest"]) + " · actual=" + S(rp?["actual_digest"]);
        var cov = report["coverage"] as JsonObject;
        CoverageText.Text = "覆盖 " + S(cov?["covered"]) + "/" + S(cov?["total_blocks"]) + " · missing=" + (cov?["missing"]?.ToJsonString() ?? "[]") +
            " · overlap=" + (cov?["overlap"]?.ToJsonString() ?? "[]");
        IssuesList.Items.Clear();
        if (report["issues"] is JsonArray issues)
        {
            foreach (var n in issues)
            {
                if (n is not JsonObject it) continue;
                IssuesList.Items.Add(S(it["code"]) + " · " + S(it["path"]) + " · " + S(it["message"]) + " · fix: " + S(it["fix"]));
            }
        }
        if (IssuesList.Items.Count == 0) IssuesList.Items.Add("（无问题）");
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Reflows;
        if (svc is null || _reflowId.Length == 0) { ApplyStatusText.Text = "先载入回槽草案"; return; }
        if (ConfirmApplyCheck.IsChecked != true) { ApplyStatusText.Text = "请先勾选「我确认…」——未确认不写库（NF-RFL-009）"; return; }
        var res = svc.Apply(_reflowId, _lastDigest.Length > 0 ? _lastDigest : null, confirm: true);
        if (!res.Ok) { ApplyStatusText.Text = "apply 被拒：" + Err(res); return; }
        var r = res.Result as JsonObject;
        ApplyStatusText.Text = "已入库新做法：recipe=" + S(r?["recipe"]?["id"]) + " · template=" + S(r?["template"]?["id"]) +
            " · spec=" + S(r?["spec"]?["id"]) + " · reflow_digest=" + S(r?["reflow_digest"]) +
            " · already_applied=" + S(r?["already_applied"]);
        AppliedList.Items.Clear();
        AppliedList.Items.Add("recipe " + S(r?["recipe"]?["path"]) + " · " + S(r?["recipe"]?["digest"]));
        AppliedList.Items.Add("spec " + S(r?["spec"]?["path"]) + " · " + S(r?["spec"]?["digest"]));
        AppliedList.Items.Add("template " + S(r?["template"]?["path"]) + " · tree=" + S(r?["template"]?["tree"]));
        if (r?["assets"] is JsonArray assets)
            foreach (var n in assets)
                if (n is JsonObject a) AppliedList.Items.Add("asset " + S(a["id"]) + " · " + S(a["kind"]) + " · " + S(a["digest"]) + " · " + S(a["path"]));
        if (r?["rules"] is JsonArray rules)
            foreach (var n in rules)
                if (n is JsonObject ru) AppliedList.Items.Add("rule " + S(ru["id"]) + " · " + S(ru["severity"]) + " · " + S(ru["description"]));
        AppliedList.Items.Add("下一单：recipe start " + S(r?["recipe"]?["id"]) + " --spec " + S(r?["spec"]?["path"]));
        SetDraft(r?["reflow"] as JsonObject);
    }
}
