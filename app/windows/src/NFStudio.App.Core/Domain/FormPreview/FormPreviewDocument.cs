using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.FormPreview;

/// <summary>A-02：typed preview 读面 + 原样载荷（载荷仅用于回传 preview-verify / preview-source，页面只读 View）。</summary>
public sealed class FormPreviewDocument
{
    private FormPreviewDocument(JsonObject payload, FormPreviewView view)
    {
        Payload = payload;
        View = view;
    }

    internal JsonObject Payload { get; }
    public FormPreviewView View { get; }

    internal static FormPreviewDocument? From(CoreResponse response, FormPreviewView view) =>
        response.Result is JsonObject payload ? new FormPreviewDocument(payload, view) : null;

    /// <summary>解析内联 artifact 文本：不是 JSON object 返回 null（页面沿用旧 NF-PRV-005 文案），语法错误向上抛给页面旧 catch。</summary>
    internal static JsonObject? ParseArtifact(string text) => JsonNode.Parse(text) as JsonObject;
}
