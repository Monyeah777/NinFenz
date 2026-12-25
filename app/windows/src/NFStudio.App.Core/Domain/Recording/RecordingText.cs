using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Recording;

/// <summary>A-02：旧 RecordingPage.S()/Raw()/Truth() 的 typed 等价物与旧展示文案格式化；缺失/JSON null 为空串。</summary>
public static class RecordingText
{
    public static JsonElement? Root(CoreResponse response)
    {
        var result = response.Result;
        if (result is null) return null;
        try
        {
            var element = JsonSerializer.SerializeToElement(result);
            return element.ValueKind == JsonValueKind.Object ? element : null;
        }
        catch (NotSupportedException) { return null; }
        catch (InvalidOperationException) { return null; }
    }

    public static string NodeText(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        if (value.ValueKind == JsonValueKind.String) return value.GetString() ?? "";
        return JsonSerializer.Serialize(value);
    }

    public static string Raw(JsonElement? node)
    {
        if (node is null) return "";
        var value = node.Value;
        if (value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return "";
        return JsonSerializer.Serialize(value);
    }

    public static JsonElement? Property(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object) return null;
        return parent.TryGetProperty(name, out var value) ? value : null;
    }

    public static JsonElement? Property(JsonElement? parent, string name) =>
        parent is null ? null : Property(parent.Value, name);

    public static JsonElement? Object(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Object ? value : null;
    }

    public static JsonElement? Object(JsonElement? parent, string name) =>
        parent is null ? null : Object(parent.Value, name);

    public static string Read(JsonElement parent, string name) => NodeText(Property(parent, name));

    public static string Read(JsonElement? parent, string name) =>
        parent is null ? "" : Read(parent.Value, name);

    public static string RawValue(JsonElement parent, string name) => Raw(Property(parent, name));

    public static string RawValue(JsonElement? parent, string name) =>
        parent is null ? "" : RawValue(parent.Value, name);

    /// <summary>旧 PageUi.Truth 语义：JSON true 或大小写不敏感字符串 true。</summary>
    public static bool Truth(JsonElement? node)
    {
        if (node is null) return false;
        var value = node.Value;
        if (value.ValueKind == JsonValueKind.True) return true;
        if (value.ValueKind == JsonValueKind.String)
            return string.Equals(value.GetString(), "true", StringComparison.OrdinalIgnoreCase);
        return false;
    }

    public static bool Truth(JsonElement parent, string name) => Truth(Property(parent, name));

    public static List<JsonElement> ObjectItems(JsonElement parent, string name)
    {
        var items = new List<JsonElement>();
        var value = Property(parent, name);
        if (value is null || value.Value.ValueKind != JsonValueKind.Array) return items;
        foreach (var item in value.Value.EnumerateArray())
            if (item.ValueKind == JsonValueKind.Object) items.Add(item.Clone());
        return items;
    }

    public static int ArrayCount(JsonElement parent, string name)
    {
        var value = Property(parent, name);
        return value is not null && value.Value.ValueKind == JsonValueKind.Array ? value.Value.GetArrayLength() : 0;
    }

    public static string StepLine(RecordingStepView st)
    {
        var mark = st.Exposure == "public" || st.Exposure.Length == 0 ? "" : " 🔒";
        return "#" + st.Seq + " [" + st.Action + "] " + st.Label + " · " + st.Status +
               " · exposure=" + st.Exposure + mark + " · 结果: " + st.Preview;
    }

    public static string Banner(RecordingDraftView d) =>
        d.State == "recording"
            ? "● 录制中 · " + d.StepCount + " 步"
            : "○ " + d.State + " · " + d.StepCount + " 步（已冻结/已停止）";

    public static string StepStatus(RecordingDraftView d) =>
        d.State == "recording"
            ? "录制中 · 已有 " + d.StepCount + " 步；可继续记录语义动作，停止后审阅。"
            : (d.State == "replay_ok" ? "回放通过（replay_ok）：可确认保存为新做法。" : "审阅/重验后请 Replay；最终 digest 一致才可保存。");

    public static string StepDetail(RecordingStepView st) =>
        "选中 #" + st.Seq + " [" + st.Action + "] " + st.Label + " · status=" + st.Status +
        " · exposure=" + st.Exposure + " · target=" + st.Target +
        " · before=" + st.BeforeDigest + " → after=" + st.AfterDigest +
        (st.Exposure != "public" ? " · 敏感值只记 [redacted] + value_digest（原文不显示、不写入录制）" : "") +
        (st.HasOriginal ? " · original/diff=" + st.OriginalDiff : "");

    public static string ReplayStatus(RecordingReplayView r, bool includeReplayDigest = false) =>
        "回放 ok=" + r.OkText + " · fresh_root=" + r.FreshRoot +
        " · final_digest=" + r.FinalDigest + " · expected=" + r.ExpectedFinalDigest +
        (includeReplayDigest ? " · replay_digest=" + r.ReplayDigest : "");

    public static string ReplayStepLine(RecordingReplayStepView row) =>
        "#" + row.Seq + " [" + row.Action + "] " + (row.Match ? "match" : row.Status) +
        " · expected_after=" + row.ExpectedAfter + " · actual_after=" + row.ActualAfter;

    public static string ReplayFailure(RecordingFailureView f, bool includeMessage = false) =>
        "回放失败 seq=" + f.Seq + " · code=" + f.Code + " · expected=" + f.Expected + " · actual=" + f.Actual +
        (includeMessage ? "\nmessage: " + f.Message : "") + "\nfix: " + f.Fix;

    public static string CheckStatus(RecordingCheckView c) =>
        "verdict=" + c.Verdict + " · ok=" + c.OkText + " · state=" + c.State +
        " · chain_ok=" + c.ChainOk + " · dependencies_ok=" + c.DependenciesOk +
        " · digest_ok=" + c.DigestOk + " · base_ok=" + c.BaseOk +
        " · recording_digest=" + c.RecordingDigest;

    public static string CheckIssues(RecordingCheckView c)
    {
        var lines = new List<string>();
        foreach (var it in c.Issues)
            lines.Add(it.Code + " · seq=" + it.Seq + " · " + it.Path + " · " + it.Message + " · fix: " + it.Fix);
        foreach (var dp in c.Dependencies)
            lines.Add("依赖: 第 " + dp.Seq + " 步需要 " + dp.What + "（缺失来源 seq=" + dp.NeedsSeq + "）");
        return lines.Count == 0 ? (c.Ok ? "完整性校验通过" : "") : string.Join("\n", lines);
    }

    public static string RedactionsSuffix(IReadOnlyList<RecordingRedactionView> reds)
    {
        var items = new List<string>();
        foreach (var r in reds)
            items.Add("seq=" + r.Seq + ":" + r.Field + "(" + r.Exposure + ")");
        return "\n敏感脱敏登记（原文不入录制/错误/recipe）: " + string.Join(", ", items);
    }

    public static string SaveStatus(RecordingSaveResultView s) =>
        "已保存新做法：recipe=" + s.RecipeId + " v" + s.RecipeVersion +
        " · digest=" + s.RecipeDigest + " · already_saved=" + s.AlreadySaved +
        " · spec=" + s.SpecId + " · graph=" + s.GraphId +
        "（新 id/version；derived_from.kind=recipe-recording；旧 order/recipe 未改）";
}