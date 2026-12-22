using System.Text;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

/// <summary>nf-iade-receipt/1：操作/资产回执；本机密钥，不是第三方身份。</summary>
public sealed class IadeReceiptService
{
    private readonly string _dir;
    private readonly IadeSigningService _signing;

    public IadeReceiptService(string home, IadeSigningService? signing = null)
    {
        _dir = Path.Combine(home, "iade", "receipts");
        _signing = signing ?? new IadeSigningService(home);
    }

    public CoreResponse Create(string subjectDigest, string operation, string actor)
    {
        if (!System.Text.RegularExpressions.Regex.IsMatch(subjectDigest, "^[0-9a-f]{64}$"))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", "subject_digest 非法", "使用 sha256", 2));
        if (string.IsNullOrWhiteSpace(operation) || string.IsNullOrWhiteSpace(actor))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", "operation/actor 不能为空", "补充字段", 2));
        var payloadDigest = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
            Encoding.UTF8.GetBytes(subjectDigest + "\n" + operation + "\n" + actor))).ToLowerInvariant();
        var payload = new JsonObject
        {
            ["schema"] = "nf-iade-receipt/1",
            ["id"] = "r_" + Guid.NewGuid().ToString(),
            ["subject_digest"] = subjectDigest,
            ["operation"] = operation,
            ["actor"] = actor,
            ["created_at"] = DateTimeOffset.UtcNow.ToString("O"),
            ["payload_digest"] = payloadDigest
        };
        var signature = _signing.Sign(Encoding.UTF8.GetBytes(SigningText(payload)));
        var receipt = (JsonObject)payload.DeepClone();
        receipt["signature"] = signature;
        Directory.CreateDirectory(_dir);
        var id = payload["id"]!.GetValue<string>();
        var path = Path.Combine(_dir, id + ".json");
        AtomicFile.WriteAllText(path, receipt.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
        return new CoreResponse(true, 0, receipt, null);
    }

    private static string SigningText(JsonObject receipt) => string.Join("\n",
        receipt["schema"]?.GetValue<string>() ?? "",
        receipt["id"]?.GetValue<string>() ?? "",
        receipt["subject_digest"]?.GetValue<string>() ?? "",
        receipt["operation"]?.GetValue<string>() ?? "",
        receipt["actor"]?.GetValue<string>() ?? "",
        receipt["created_at"]?.GetValue<string>() ?? "",
        receipt["payload_digest"]?.GetValue<string>() ?? "");

    public CoreResponse Verify(JsonObject receipt)
    {
        var signature = receipt["signature"]?.GetValue<string>();
        if (string.IsNullOrEmpty(signature))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", "回执缺 signature", "检查回执", 2));
        var payload = (JsonObject)receipt.DeepClone();
        payload.Remove("signature");
        var subject = payload["subject_digest"]?.GetValue<string>() ?? "";
        var operation = payload["operation"]?.GetValue<string>() ?? "";
        var actor = payload["actor"]?.GetValue<string>() ?? "";
        var expected = payload["payload_digest"]?.GetValue<string>() ?? "";
        var actual = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
            Encoding.UTF8.GetBytes(subject + "\n" + operation + "\n" + actor))).ToLowerInvariant();
        if (expected != actual)
            return new CoreResponse(false, 2, null, new CoreError("NF-E-003", "payload_digest 不匹配", "回执被改", 2));
        var ok = _signing.Verify(Encoding.UTF8.GetBytes(SigningText(payload)), signature, _signing.PublicKeyBase64());
        return ok
            ? new CoreResponse(true, 0, new JsonObject { ["verified"] = true }, null)
            : new CoreResponse(false, 2, null, new CoreError("NF-E-003", "签名不匹配", "回执被改", 2));
    }
}
