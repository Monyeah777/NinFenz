namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：详情页错误/状态文案的单一来源（与旧页面逐字一致；页面只做控件绑定）。</summary>
public static class OrderPageText
{
    public static string CoreNotReady(string? coreError) => "核心尚未就绪：" + (coreError ?? "请稍后重试");
    public static string LockNotReady(string? coreError) => "核心/订单尚未就绪：" + (coreError ?? "请先载入订单");
    public const string NoOrderPath = "没有生产单路径";
    public const string UnknownReadFailure = "读取失败：未知错误";
    public const string OrderNotLoaded = "订单尚未载入";
    public const string NoAddressToCopy = "没有地址可复制";
    public static string Copied(string text) => "已复制: " + text;
    public static string CopyFailed(string message) => "复制失败: " + message;
    public static string CopyAddressText(string? addressLine) => (addressLine ?? "").Replace("对象地址: ", "").Trim();
    public const string ParamSaved = "已保存 parameters（draft）";
    public const string NoPendingParamSave = "没有待确认的参数保存请求";
    public static string ParamSaveRejected(string? code, string? message, string? fix) => "保存被拒：" + (code ?? "") + " · " + (message ?? "") + " · " + (fix ?? "");
    public static string SaveConfirmRejected(string? message, string? fix) => "保存被拒：" + (message ?? "") + " · " + (fix ?? "");
}
