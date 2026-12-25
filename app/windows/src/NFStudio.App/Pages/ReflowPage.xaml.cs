using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Reflow;
using NFStudio.App.Core.Domain.Ui;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-11 回槽向导：从已完成 run 的真实交付物起步 → 逐块定角色（slot/fixed/asset/rule/omit）
/// → 校验并回放 → 显式确认后入库为新做法/模板/资产/规则。
/// A-02：读/展示/操作路径经 Domain/Reflow 的 typed view model；本页不再接触 JSON 节点。
/// </summary>
public sealed partial class ReflowPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private ReflowPageViewModel? _vm;
    private ReflowDraftView? _draft;
    private readonly List<ReflowBlockView> _blocks = new();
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

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _vm = null;
        if (_svc.Reflows is not null) _vm = new ReflowPageViewModel(_svc.Reflows);
        RootText.Text = "数据根：" + (_svc.Reflows?.Root ?? "(未就绪)") + " · 回槽草案/块快照/新对象都写在这里，不覆盖旧对象";
        var oid = e.Parameter as string ?? "";
        if (!string.IsNullOrWhiteSpace(oid))
        {
            OrderIdBox.Text = oid;
            OnStart(this, new RoutedEventArgs());
        }
    }

    private void OnStart(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Reflows;
        if (svc is null) { SourceStatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试"); ErrorState.Show(PageStates.ReflowCoreNotReady(_svc.Error)); return; }
        ErrorState.Hide();
        if (_vm is null) _vm = new ReflowPageViewModel(svc);
        var orderId = (OrderIdBox.Text ?? "").Trim();
        var call = _vm.Start(orderId, string.IsNullOrWhiteSpace(RunBox.Text) ? "latest" : RunBox.Text.Trim(),
            string.IsNullOrWhiteSpace(SdirBox.Text) ? null : SdirBox.Text.Trim());
        if (!call.Response.Ok) { SourceStatusText.Text = "载入/起步失败：" + Err(call.Response); ErrorState.Show(PageStates.ReflowLoadFailed(Err(call.Response))); return; }
        SetDraft(call.Value);
        var blocks = _draft?.Source?.Blocks;
        SourceStatusText.Text = ReflowText.StartStatus(_draft, blocks?.Count ?? 0);
    }

    private void SetDraft(ReflowDraftView? d)
    {
        _draft = d;
        if (d is null) return;
        _reflowId = d.Id ?? "";
        ReflowDigestText.Text = ReflowText.DigestLine(d);
        BlocksList.Items.Clear();
        _blocks.Clear();
        if (d.Source?.Blocks is { } arr)
        {
            foreach (var b in arr)
            {
                _blocks.Add(b);
                BlocksList.Items.Add(ReflowText.BlockLine(b));
            }
        }
        DecisionsList.Items.Clear();
        if (d.Decisions is { } ds)
            foreach (var dd in ds) DecisionsList.Items.Add(ReflowText.DecisionLine(dd));
        if (_blocks.Count > 0 && BlocksList.SelectedIndex < 0) BlocksList.SelectedIndex = 0;
        UpdateSelectedBlockInfo();
    }

    private ReflowBlockView? SelectedBlock()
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
        BlockDetailText.Text = ReflowText.BlockDetail(b);
        SourceAddressText.Text = ReflowText.SourceAddress(_draft?.Source, b);
    }

    private static string Selection(ComboBox box, string fallback = "") => box.SelectedItem as string ?? fallback;

    private ReflowDecisionForm DecisionForm(ReflowBlockView b) => new(
        Selection(RoleBox), b.BlockId, RangeStartBox.Text, RangeEndBox.Text,
        SlotNameBox.Text, Selection(SlotKindBox, "text"), SlotRequiredCheck.IsChecked == true,
        SlotIdBox.Text, SlotExampleBox.Text, SlotConstraintsBox.Text,
        Selection(AssetKindBox, "text"), AssetNameBox.Text, LicenseBox.Text, SourceLabelBox.Text,
        Selection(LandingBox, "slot_constraint"), AppliesToBox.Text, Selection(SeverityBox, "error"),
        Selection(ConstraintOpBox, "non_empty"), ConstraintValueBox.Text, ReasonBox.Text);

    private ReflowDecisionDraft? BuildDecision()
    {
        var b = SelectedBlock();
        if (b is null) { DecideStatusText.Text = "先选一个源块"; return null; }
        var built = ReflowDecisionBuilder.Build(DecisionForm(b));
        if (built.Decision is null) { DecideStatusText.Text = built.Error ?? ""; return null; }
        return built.Decision;
    }

    private void OnDecide(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Reflows;
        if (svc is null || _reflowId.Length == 0) { DecideStatusText.Text = "先载入回槽草案"; return; }
        var dec = BuildDecision();
        if (dec is null) return;
        if (_vm is null) _vm = new ReflowPageViewModel(svc);
        var call = _vm.Decide(_reflowId, dec, append: !string.IsNullOrWhiteSpace(RangeStartBox.Text));
        if (!call.Response.Ok) { DecideStatusText.Text = "decide 失败：" + Err(call.Response); return; }
        SetDraft(call.Value);
        DecideStatusText.Text = "已记录 " + Selection(RoleBox) + " 决定；当前共 " + (_draft?.Decisions?.Count ?? 0) + " 条";
    }

    private void OnRemoveDecision(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Reflows;
        if (svc is null || _reflowId.Length == 0) { DecideStatusText.Text = "先载入回槽草案"; return; }
        var b = SelectedBlock();
        if (b is null) { DecideStatusText.Text = "先选一个源块"; return; }
        if (_vm is null) _vm = new ReflowPageViewModel(svc);
        var call = _vm.DecideRemoveBlock(_reflowId, b.BlockId ?? "");
        if (!call.Response.Ok) { DecideStatusText.Text = "清除失败：" + Err(call.Response); return; }
        SetDraft(call.Value);
        DecideStatusText.Text = "已清除该块决定";
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Reflows;
        if (svc is null) { CheckStatusText.Text = "先载入回槽草案"; ErrorState.Show(PageStates.ReflowCoreNotReady(_svc.Error)); return; }
        if (_reflowId.Length == 0) { CheckStatusText.Text = "先载入回槽草案"; return; }
        if (_vm is null) _vm = new ReflowPageViewModel(svc);
        var call = _vm.Check(_reflowId, FromLibraryCheck.IsChecked == true);
        if (!call.Response.Ok) { CheckStatusText.Text = "check 调用失败：" + Err(call.Response); ErrorState.Show(PageStates.ReflowCheckFailed(Err(call.Response))); return; }
        ErrorState.Hide();
        if (call.Value?.Reflow is not null) SetDraft(call.Value.Reflow);
        var report = call.Value?.Report;
        if (report is null) { CheckStatusText.Text = "check 未返回 report"; return; }
        _lastDigest = report.ReflowDigest ?? "";
        CheckStatusText.Text = ReflowText.CheckStatus(report);
        ReplayText.Text = ReflowText.ReplayLine(report.Replay);
        CoverageText.Text = ReflowText.CoverageLine(report.Coverage);
        IssuesList.Items.Clear();
        HideNoIssues();
        if (report.Issues is { } issues)
            foreach (var it in issues) IssuesList.Items.Add(ReflowText.IssueLine(it));
        if (IssuesList.Items.Count == 0) ShowNoIssues();
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Reflows;
        if (svc is null || _reflowId.Length == 0) { ApplyStatusText.Text = "先载入回槽草案"; return; }
        if (ConfirmApplyCheck.IsChecked != true) { ApplyStatusText.Text = "请先勾选「我确认…」——未确认不会写入"; return; }
        if (_vm is null) _vm = new ReflowPageViewModel(svc);
        var call = _vm.Apply(_reflowId, _lastDigest.Length > 0 ? _lastDigest : null, confirm: true);
        if (!call.Response.Ok) { ApplyStatusText.Text = "apply 被拒：" + Err(call.Response); return; }
        var r = call.Value ?? new ReflowApplyView();
        ApplyStatusText.Text = ReflowText.ApplyStatus(r);
        AppliedList.Items.Clear();
        AppliedList.Items.Add(ReflowText.AppliedRecipeLine(r));
        AppliedList.Items.Add(ReflowText.AppliedSpecLine(r));
        AppliedList.Items.Add(ReflowText.AppliedTemplateLine(r));
        if (r.Assets is { } assets)
            foreach (var a in assets) AppliedList.Items.Add(ReflowText.AppliedAssetLine(a));
        if (r.Rules is { } rules)
            foreach (var ru in rules) AppliedList.Items.Add(ReflowText.AppliedRuleLine(ru));
        AppliedList.Items.Add(ReflowText.NextCommandLine(r));
        SetDraft(r.Reflow);
    }
}
