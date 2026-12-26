using System.Globalization;
using System.Text.Json;

namespace NFStudio.App.Core.Domain.Reflow;

/// <summary>A-02：ReflowPage 的旧文案逐字组装（列表行/摘要/回放/覆盖/入库）；页面只赋值，不再拼 JSON。</summary>
public static class ReflowText
{
    public static string Text(string? value) => value ?? "";

    /// <summary>旧 S(JsonValue bool) 读面：true/false 小写；缺失为空串。</summary>
    public static string Bool(bool? value) => value.HasValue ? (value.Value ? "true" : "false") : "";

    /// <summary>旧 S(JsonValue number) 读面：十进制文本；缺失为空串。</summary>
    public static string Number(long? value) => value?.ToString(CultureInfo.InvariantCulture) ?? "";

    /// <summary>旧 cov?["missing"]?.ToJsonString() ?? "[]" 读面。</summary>
    public static string ArrayText(List<string>? values) => values is null ? "[]" : JsonSerializer.Serialize(values);

    public static string BlockLine(ReflowBlockView block)
    {
        var where = block.Anchor is null
            ? CoreUxText.Get("UxCode_Reflow_Unanchored")
            : "@" + Number(block.Anchor.Start) + ".." + Number(block.Anchor.End);
        var txt = block.Text ?? "";
        if (txt.Length > 32) txt = txt[..32] + "…";
        return Text(block.BlockId) + " · " + Text(block.BlockType) + " · " + where + " · " + txt;
    }

    public static string DecisionLine(ReflowDecisionView decision)
    {
        var role = Text(decision.Role);
        var extra = "";
        if (role == "slot") extra = " " + Text(decision.Slot?.SlotId) + "=" + Text(decision.Slot?.Name);
        else if (role == "asset") extra = " " + Text(decision.Asset?.Id);
        else if (role == "rule") extra = " " + Text(decision.Rule?.Landing) + " applies_to=" + Text(decision.Rule?.AppliesTo);
        else if (role == "omit") extra = " reason=" + Text(decision.Reason);
        return Text(decision.Id) + " · " + role + " · block=" + Text(decision.Selector?.BlockId) + extra;
    }

    public static string DigestLine(ReflowDraftView draft) =>
        "reflow_id=" + Text(draft.Id) + " · state=" + Text(draft.State) + " · reflow_digest=" + Text(draft.ReflowDigest) +
        " · replay.matched=" + Bool(draft.Replay?.Matched);

    public static string BlockDetail(ReflowBlockView block) =>
        CoreUxText.Format("UxCode_Reflow_BlockDetailFormat", Text(block.BlockId), Text(block.BlockType),
            Text(block.BlockHash), Text(block.TextDigest), Text(block.Text));

    public static string SourceAddress(ReflowSourceView? source, ReflowBlockView block)
    {
        var oid = Text(source?.OrderRef?.OrderId);
        var rev = Number(source?.OrderRef?.Revision);
        var runTail = Text(source?.RunRef?.RunDir).Split('/').Last();
        var docId = Text(source?.DocumentId);
        return CoreUxText.Format("UxCode_Reflow_SourceAddressFormat", oid, rev, runTail, docId, Text(block.BlockId));
    }

    public static string StartStatus(ReflowDraftView? draft, int blockCount) =>
        CoreUxText.Format("UxCode_Reflow_StartStatusFormat", Text(draft?.State), blockCount);

    public static string CheckStatus(ReflowCheckReportView report) =>
        "verdict=" + Text(report.Verdict) + " · ok=" + Bool(report.Ok) + " · state=" + Text(report.State) +
        " · reflow_digest=" + Text(report.ReflowDigest);

    public static string ReplayLine(ReflowReplayView? replay) =>
        CoreUxText.Format("UxCode_Reflow_ReplayLineFormat", Text(replay?.CompareRule), Bool(replay?.Matched),
            Text(replay?.ExpectedDigest), Text(replay?.ActualDigest));

    public static string CoverageLine(ReflowCoverageView? coverage) =>
        CoreUxText.Format("UxCode_Reflow_CoverageLineFormat", Number(coverage?.Covered), Number(coverage?.TotalBlocks),
            ArrayText(coverage?.Missing), ArrayText(coverage?.Overlap));

    public static string IssueLine(ReflowIssueView issue) =>
        Text(issue.Code) + " · " + Text(issue.Path) + " · " + Text(issue.Message) + " · fix: " + Text(issue.Fix);

    public static string ApplyStatus(ReflowApplyView apply) =>
        CoreUxText.Format("UxCode_Reflow_ApplyStatusFormat", Text(apply.Recipe?.Id), Text(apply.Template?.Id),
            Text(apply.Spec?.Id), Text(apply.ReflowDigest), Bool(apply.AlreadyApplied));

    public static string AppliedRecipeLine(ReflowApplyView apply) =>
        "recipe " + Text(apply.Recipe?.Path) + " · " + Text(apply.Recipe?.Digest);

    public static string AppliedSpecLine(ReflowApplyView apply) =>
        "spec " + Text(apply.Spec?.Path) + " · " + Text(apply.Spec?.Digest);

    public static string AppliedTemplateLine(ReflowApplyView apply) =>
        "template " + Text(apply.Template?.Path) + " · tree=" + Text(apply.Template?.Tree);

    public static string AppliedAssetLine(ReflowAppliedAssetView asset) =>
        "asset " + Text(asset.Id) + " · " + Text(asset.Kind) + " · " + Text(asset.Digest) + " · " + Text(asset.Path);

    public static string AppliedRuleLine(ReflowAppliedRuleView rule) =>
        "rule " + Text(rule.Id) + " · " + Text(rule.Severity) + " · " + Text(rule.Description);

    public static string NextCommandLine(ReflowApplyView apply) =>
        CoreUxText.Format("UxCode_Reflow_NextCommandLineFormat", Text(apply.Recipe?.Id), Text(apply.Spec?.Path));
}
