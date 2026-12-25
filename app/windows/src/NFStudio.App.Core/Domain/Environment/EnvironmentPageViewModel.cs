using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.Environment;

/// <summary>A-02：EnvironmentPage 的 typed 状态。Current / Previous 是页面唯一读面；
/// 捕获/显示/清屏的旧状态切换（含「清屏不清 previous」）在这里。
/// 回传 environment-diff / environment-save 需要核心原始指纹对象：仅本 VM 作为薄边界保留
/// CoreResponse.Result 的原始对象（经 typed view 的 RawJson 原样还原，不重塑字段、不重算 digest）。</summary>
public sealed class EnvironmentPageViewModel
{
    private JsonObject? _currentRaw;
    private JsonObject? _previousRaw;

    public EnvironmentFingerprintView? Current { get; private set; }
    public EnvironmentFingerprintView? Previous { get; private set; }

    /// <summary>当前指纹的原始核心对象；Current 非 null 时非 null。</summary>
    public JsonObject? CurrentRaw => _currentRaw;

    /// <summary>上一次采集的原始核心对象；Previous 非 null 时非 null。</summary>
    public JsonObject? PreviousRaw => _previousRaw;

    /// <summary>旧 ClearDisplay：只清当前指纹与当前原始对象，_previous 保留（旧代码未清）。</summary>
    public void ClearCurrent()
    {
        Current = null;
        _currentRaw = null;
    }

    /// <summary>旧 OnCapture 成功分支：已有 current 时先把它挪成 previous，再放新指纹。</summary>
    public void AcceptCapture(EnvironmentFingerprintView fingerprint)
    {
        ArgumentNullException.ThrowIfNull(fingerprint);
        if (Current is not null)
        {
            Previous = Current;
            _previousRaw = _currentRaw;
        }
        Current = fingerprint;
        _currentRaw = FingerprintObject(fingerprint);
    }

    /// <summary>旧 OnShow 成功分支（ClearDisplay 之后）：只换 current，不动 previous。</summary>
    public void AcceptShown(EnvironmentFingerprintView fingerprint)
    {
        ArgumentNullException.ThrowIfNull(fingerprint);
        Current = fingerprint;
        _currentRaw = FingerprintObject(fingerprint);
    }

    private static JsonObject FingerprintObject(EnvironmentFingerprintView fp)
    {
        if (string.IsNullOrEmpty(fp.RawJson)) return new JsonObject();
        return JsonNode.Parse(fp.RawJson) as JsonObject ?? new JsonObject();
    }
}
