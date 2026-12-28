namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：详情页错误/状态文案的单一来源（与旧页面逐字一致；页面只做控件绑定）。</summary>
public static class OrderPageText
{
    public static string CoreNotReady(string? coreError) => CoreUxText.Get("UxCode_CoreA_OrderDetailText_001") + (coreError ?? CoreUxText.Get("UxCode_CoreA_OrderDetailText_002"));
    public static string LockNotReady(string? coreError) => CoreUxText.Get("UxCode_CoreA_OrderDetailText_003") + (coreError ?? CoreUxText.Get("UxCode_CoreA_OrderDetailText_004"));
    public static string NoOrderPath => CoreUxText.Get("UxCode_CoreA_OrderDetailText_005");
    public static string UnknownReadFailure => CoreUxText.Get("UxCode_CoreA_OrderDetailText_006");
    public static string OrderNotLoaded => CoreUxText.Get("UxCode_CoreA_OrderDetailText_007");
    public static string NoAddressToCopy => CoreUxText.Get("UxCode_CoreA_OrderDetailText_008");
    public static string Copied(string text) => CoreUxText.Get("UxCode_CoreA_OrderDetailText_009") + text;
    public static string CopyFailed(string message) => CoreUxText.Get("UxCode_CoreA_OrderDetailText_010") + message;
    public static string CopyAddressText(string? addressLine) => (addressLine ?? "").Replace(CoreUxText.Get("UxCode_CoreA_OrderDetailText_011"), "").Trim();
    public static string ParamSaved => CoreUxText.Get("UxCode_CoreA_OrderDetailText_012");
    public static string NoPendingParamSave => CoreUxText.Get("UxCode_CoreA_OrderDetailText_013");
    public static string ParamSaveRejected(string? code, string? message, string? fix)
    {
        // P11: lead with the human reason and next step; the error code is supplementary.
        var reason = string.IsNullOrWhiteSpace(message) ? CoreUxText.Get("UxCode_OrderPanels_038") : message;
        var nextStep = string.IsNullOrWhiteSpace(fix) ? "" : " · " + fix;
        var codeSuffix = string.IsNullOrWhiteSpace(code) ? "" : " · " + code;
        return CoreUxText.Get("UxCode_CoreA_OrderDetailText_014") + reason + nextStep + codeSuffix;
    }
    public static string SaveConfirmRejected(string? message, string? fix) => CoreUxText.Get("UxCode_CoreA_OrderDetailText_014") + (message ?? "") + " · " + (fix ?? "");
}
