using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.Reflow;

/// <summary>page 的 decide 表单原始控件值（角色/选区/槽位/资产/规则/丢弃）；解析与报错文案在 ReflowDecisionBuilder 内（与旧页面逐字一致）。</summary>
public sealed record ReflowDecisionForm(
    string? Role, string? BlockId, string? RangeStartText, string? RangeEndText,
    string? SlotNameText, string? SlotKind, bool SlotRequired, string? SlotIdText, string? SlotExampleText, string? SlotConstraintsText,
    string? AssetKind, string? AssetNameText, string? LicenseText, string? SourceLabelText,
    string? RuleLanding, string? AppliesToText, string? RuleSeverity, string? ConstraintOp, string? ConstraintValueText,
    string? ReasonText);

/// <summary>A-02：typed 决定句柄。JsonObject 只在这里（App.Core）构造并交给既有 ReflowService.Decide。</summary>
public sealed class ReflowDecisionDraft
{
    private readonly JsonObject _document;
    internal ReflowDecisionDraft(JsonObject document) { _document = document; }
    internal JsonObject Document => _document;
}

/// <summary>决定构造结果：成功给 Decision，失败给旧页面 DecideStatusText 文案。</summary>
public sealed class ReflowDecisionBuildResult
{
    public ReflowDecisionDraft? Decision { get; init; }
    public string? Error { get; init; }
}

/// <summary>A-02：结构化 decide 表单 → 核心 decision 对象（角色/selector/role 子对象；范围与 constraints 校验同旧页）。</summary>
public static class ReflowDecisionBuilder
{
    public static ReflowDecisionBuildResult Build(ReflowDecisionForm form)
    {
        var role = form.Role ?? "";
        if (!TrySelector(form, out var selector, out var selectorError))
            return new() { Error = selectorError };
        var decision = new JsonObject { ["role"] = role, ["selector"] = selector };
        if (role == "slot")
        {
            var slot = BuildSlot(form, out var slotError);
            if (slot is null) return new() { Error = slotError };
            decision["slot"] = slot;
        }
        else if (role == "asset")
        {
            decision["asset"] = new JsonObject
            {
                ["kind"] = form.AssetKind ?? "text",
                ["name"] = (form.AssetNameText ?? "").Trim(),
                ["license"] = form.LicenseText ?? "",
                ["source_label"] = form.SourceLabelText ?? "",
            };
        }
        else if (role == "rule") decision["rule"] = BuildRule(form);
        else if (role == "omit") decision["reason"] = (form.ReasonText ?? "").Trim();
        return new() { Decision = new ReflowDecisionDraft(decision) };
    }

    private static bool TrySelector(ReflowDecisionForm form, out JsonObject selector, out string? error)
    {
        error = null;
        var bid = form.BlockId ?? "";
        if (!string.IsNullOrWhiteSpace(form.RangeStartText) || !string.IsNullOrWhiteSpace(form.RangeEndText))
        {
            if (!int.TryParse((form.RangeStartText ?? "").Trim(), out var rs) || !int.TryParse((form.RangeEndText ?? "").Trim(), out var re))
            {
                selector = new JsonObject();
                error = CoreUxText.Get("UxCode_Reflow_RangeSelectionNeedsIntegers");
                return false;
            }
            selector = new JsonObject { ["kind"] = "range", ["block_id"] = bid, ["start"] = rs, ["end"] = re };
            return true;
        }
        selector = new JsonObject { ["kind"] = "block", ["block_id"] = bid };
        return true;
    }

    private static JsonObject? BuildSlot(ReflowDecisionForm form, out string? error)
    {
        error = null;
        var slot = new JsonObject
        {
            ["name"] = (form.SlotNameText ?? "").Trim(),
            ["kind"] = form.SlotKind ?? "text",
            ["required"] = form.SlotRequired,
        };
        var sid = (form.SlotIdText ?? "").Trim();
        if (sid.Length > 0) slot["slot_id"] = sid;
        var example = (form.SlotExampleText ?? "").Trim();
        if (example.Length > 0) slot["example"] = example;
        var raw = (form.SlotConstraintsText ?? "").Trim();
        if (raw.Length == 0) return slot;
        try { slot["constraints"] = JsonNode.Parse(raw)?.DeepClone(); }
        catch (Exception ex) { error = CoreUxText.Format("UxCode_Reflow_ConstraintsInvalidJsonFormat", ex.Message); return null; }
        return slot;
    }

    private static JsonObject BuildRule(ReflowDecisionForm form)
    {
        var rule = new JsonObject
        {
            ["landing"] = form.RuleLanding ?? "slot_constraint",
            ["applies_to"] = (form.AppliesToText ?? "").Trim(),
            ["severity"] = form.RuleSeverity ?? "error",
        };
        var op = form.ConstraintOp ?? "non_empty";
        var raw = (form.ConstraintValueText ?? "").Trim();
        if (op != "non_empty" && raw.Length > 0)
        {
            if (int.TryParse(raw, out var iv)) rule["constraint"] = new JsonObject { ["op"] = op, ["value"] = iv };
            else rule["constraint"] = new JsonObject { ["op"] = op, ["value"] = raw };
        }
        else if (op == "non_empty") rule["constraint"] = new JsonObject { ["op"] = op };
        return rule;
    }
}
