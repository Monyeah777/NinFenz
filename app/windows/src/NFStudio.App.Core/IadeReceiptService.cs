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
            return Err(CoreUxText.Get("UxCode_CoreA_IadeReceipt_001"), CoreUxText.Get("UxCode_CoreA_IadeReceipt_002"));
        if (string.IsNullOrWhiteSpace(operation) || string.IsNullOrWhiteSpace(actor))
            return Err(CoreUxText.Get("UxCode_CoreA_IadeReceipt_003"), CoreUxText.Get("UxCode_CoreA_IadeReceipt_004"));
        var payloadDigest = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
            Encoding.UTF8.GetBytes(subjectDigest + "\n" + operation + "\n" + actor))).ToLowerInvariant();
        var id = "r_" + Guid.NewGuid().ToString();
        var payload = new JsonObject
        {
            ["schema"] = "nf-iade-receipt/1",
            ["id"] = id,
            ["subject_digest"] = subjectDigest,
            ["operation"] = operation,
            ["actor"] = actor,
            ["created_at"] = DateTimeOffset.UtcNow.ToString("O"),
            ["payload_digest"] = payloadDigest,
            // SR-05：key_fingerprint 不参与签名文本（与核心 receipt_signing_text 的 7 个字段一致），只用于标识签发钥匙。
            ["key_fingerprint"] = _signing.Fingerprint(),
            ["public_key"] = _signing.PublicKeyBase64()
        };
        var signature = _signing.Sign(Encoding.UTF8.GetBytes(SigningText(payload)));
        var receipt = (JsonObject)payload.DeepClone();
        receipt["signature"] = signature;
        Directory.CreateDirectory(_dir);
        var path = Path.Combine(_dir, id + ".json");
        AtomicFile.WriteAllText(path, receipt.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
        // SR-05：回执落盘后设为只读，防误改；写入本身是唯一临时文件 + 原子 rename。
        File.SetAttributes(path, File.GetAttributes(path) | FileAttributes.ReadOnly);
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
            return Err(CoreUxText.Get("UxCode_CoreA_IadeReceipt_005"), CoreUxText.Get("UxCode_CoreA_IadeReceipt_006"));
        var payload = (JsonObject)receipt.DeepClone();
        payload.Remove("signature");
        var subject = payload["subject_digest"]?.GetValue<string>() ?? "";
        var operation = payload["operation"]?.GetValue<string>() ?? "";
        var actor = payload["actor"]?.GetValue<string>() ?? "";
        var expected = payload["payload_digest"]?.GetValue<string>() ?? "";
        var actual = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
            Encoding.UTF8.GetBytes(subject + "\n" + operation + "\n" + actor))).ToLowerInvariant();
        if (expected != actual)
            return Err(CoreUxText.Get("UxCode_CoreA_IadeReceipt_007"), CoreUxText.Get("UxCode_CoreA_IadeReceipt_008"));
        // SR-05：优先用回执自带的公钥验签（换钥后历史回执仍可验证）；只有旧回执才回退本机公钥。
        var declared = payload["public_key"] is JsonValue pkValue ? (string?)pkValue : null;
        var declaredFp = payload["key_fingerprint"] is JsonValue fpValue ? (string?)fpValue : null;
        string? publicKey = declared;
        if (string.IsNullOrWhiteSpace(publicKey))
        {
            publicKey = _signing.ReadPublicKeyBase64();
            if (string.IsNullOrWhiteSpace(publicKey))
                return Err(CoreUxText.Get("UxCode_CoreA_IadeReceipt_009"), CoreUxText.Get("UxCode_CoreA_IadeReceipt_010"));
        }
        if (!string.IsNullOrWhiteSpace(declaredFp) && declaredFp != IadeSigningService.FingerprintOf(publicKey))
            return Err(CoreUxText.Get("UxCode_CoreA_IadeReceipt_011"), CoreUxText.Get("UxCode_CoreA_IadeReceipt_008"));
        var ok = _signing.Verify(Encoding.UTF8.GetBytes(SigningText(payload)), signature, publicKey);
        return ok
            ? new CoreResponse(true, 0, new JsonObject { ["verified"] = true }, null)
            : Err(CoreUxText.Get("UxCode_CoreA_IadeReceipt_012"), CoreUxText.Get("UxCode_CoreA_IadeReceipt_008"));
    }

    private static CoreResponse Err(string message, string fix) =>
        new CoreResponse(false, 2, null, new CoreError("NF-E-003", message, fix, 2));

}
