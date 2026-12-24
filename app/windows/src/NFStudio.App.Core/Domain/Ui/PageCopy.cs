namespace NFStudio.App.Core.Domain.Ui;

/// <summary>UX P0-6：第一批页面 H1 的用户语言运行时文案。</summary>
/// <remarks>P1 全量 i18n 之前不改 Pages 静态 x:Uid（i18n 资源门把 CJK 计数钉死）；这里按当前语言给出标题。</remarks>
public static class PageCopy
{
    public static string DeliveryTitle => Localization.IsEnglish ? "Delivery" : "交付";
    public static string BackupTitle => Localization.IsEnglish ? "Backup & restore" : "备份与恢复";
    public static string LibraryTitle => Localization.IsEnglish ? "Library" : "资料库";
    public static string MergeTitle => Localization.IsEnglish ? "Merge documents" : "合并文档";
    public static string SearchTitle => Localization.IsEnglish ? "Search" : "搜索";
    public static string SettingsTitle => Localization.IsEnglish ? "Settings" : "设置";
}
