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
            ? "未锚定"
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
        "选中 " + Text(block.BlockId) + " [" + Text(block.BlockType) + "] block_hash=" + Text(block.BlockHash) +
        " text_digest=" + Text(block.TextDigest) + " · text=" + Text(block.Text);

    public static string SourceAddress(ReflowSourceView? source, ReflowBlockView block)
    {
        var oid = Text(source?.OrderRef?.OrderId);
        var rev = Number(source?.OrderRef?.Revision);
        var runTail = Text(source?.RunRef?.RunDir).Split('/').Last();
        var docId = Text(source?.DocumentId);
        return "来源地址（V6-07）：nf://order/" + oid + "@" + rev + " · nf://order/" + oid + "@" + rev + "/run/" + runTail +
            " · nf://document/" + docId + "/block/" + Text(block.BlockId);
    }

    public static string StartStatus(ReflowDraftView? draft, int blockCount) =>
        "已打开回槽草案（state=" + Text(draft?.State) + "）· 源块 " + blockCount + " 个 · 逐块定角色，每块恰好一次决定";

    public static string CheckStatus(ReflowCheckReportView report) =>
        "verdict=" + Text(report.Verdict) + " · ok=" + Bool(report.Ok) + " · state=" + Text(report.State) +
        " · reflow_digest=" + Text(report.ReflowDigest);

    public static string ReplayLine(ReflowReplayView? replay) =>
        "回放 compare_rule=" + Text(replay?.CompareRule) + " matched=" + Bool(replay?.Matched) +
        " · expected=" + Text(replay?.ExpectedDigest) + " · actual=" + Text(replay?.ActualDigest);

    public static string CoverageLine(ReflowCoverageView? coverage) =>
        "覆盖 " + Number(coverage?.Covered) + "/" + Number(coverage?.TotalBlocks) + " · missing=" + ArrayText(coverage?.Missing) +
        " · overlap=" + ArrayText(coverage?.Overlap);

    public static string IssueLine(ReflowIssueView issue) =>
        Text(issue.Code) + " · " + Text(issue.Path) + " · " + Text(issue.Message) + " · fix: " + Text(issue.Fix);

    public static string ApplyStatus(ReflowApplyView apply) =>
        "已入库新做法：recipe=" + Text(apply.Recipe?.Id) + " · template=" + Text(apply.Template?.Id) +
        " · spec=" + Text(apply.Spec?.Id) + " · reflow_digest=" + Text(apply.ReflowDigest) +
        " · already_applied=" + Bool(apply.AlreadyApplied);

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
        "下一单：recipe start " + Text(apply.Recipe?.Id) + " --spec " + Text(apply.Spec?.Path);
}
