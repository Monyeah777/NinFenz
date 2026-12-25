using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.HumanConfirm;

/// <summary>页面 SingleSubject() 的 typed 草稿（kind/id/digest 已 Trim；kind/id 必填）。</summary>
public sealed record HumanConfirmSubjectDraft(string Kind, string Id, string Digest);

/// <summary>A-02：人工确认服务的既有签名要求 JsonObject/JsonArray 参数（服务不在本任务可改面）。
/// 这是 typed 草稿/输入文本 → human-confirm 请求对象的唯一边界；页面自身不接触任何 JSON 节点类型。</summary>
public static class HumanConfirmPayloads
{
    /// <summary>旧 SingleSubject：kind/id Trim 后都非空才有值；digest Trim 后原样进对象（空 digest 也保留，交由核心拒 NF-HC-004）。</summary>
    public static HumanConfirmSubjectDraft? Subject(string? kind, string? id, string? digest)
    {
        var k = (kind ?? "").Trim();
        var i = (id ?? "").Trim();
        var d = (digest ?? "").Trim();
        if (k.Length == 0 || i.Length == 0) return null;
        return new HumanConfirmSubjectDraft(k, i, d);
    }

    public static JsonObject ToJson(HumanConfirmSubjectDraft subject)
    {
        ArgumentNullException.ThrowIfNull(subject);
        return new JsonObject { ["kind"] = subject.Kind, ["id"] = subject.Id, ["digest"] = subject.Digest };
    }

    /// <summary>旧 `new JsonArray { sub }`（Gate / GateApply 的 subjects 入参）。</summary>
    public static JsonArray Subjects(HumanConfirmSubjectDraft subject) => new() { ToJson(subject) };

    /// <summary>旧 OnBatch：`JsonNode.Parse(BatchSubjectsBox.Text) as JsonArray`；语法错误/非数组/空文本 → null。</summary>
    public static JsonArray? ParseSubjects(string? text)
    {
        try { return JsonNode.Parse(text ?? "") as JsonArray; }
        catch (Exception) { return null; }
    }

    /// <summary>旧 OnBatch 的 BatchDigestsBox 切分：按 \n \r , 空格 RemoveEmptyEntries 后逐项 Trim，非空才收。</summary>
    public static JsonArray Digests(string? raw)
    {
        var digests = new JsonArray();
        foreach (var line in (raw ?? "").Split(new[] { '\n', '\r', ',', ' ' }, StringSplitOptions.RemoveEmptyEntries))
        {
            var d = line.Trim();
            if (d.Length > 0) digests.Add(d);
        }
        return digests;
    }
}
