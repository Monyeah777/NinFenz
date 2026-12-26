namespace NFStudio.App.Core.Domain.Ui;

/// <summary>UX P0-6：第一批页面 H1 的用户语言运行时文案。</summary>
/// <remarks>P1 全量 i18n 之前不改 Pages 静态 x:Uid（i18n 资源门把 CJK 计数钉死）；这里按当前语言给出标题。</remarks>
public static class PageCopy
{
    public static string DeliveryTitle => CoreUxText.Get("UxCode_PageCopy_DeliveryTitle");
    public static string BackupTitle => CoreUxText.Get("UxCode_PageCopy_BackupTitle");
    public static string LibraryTitle => CoreUxText.Get("UxCode_PageCopy_LibraryTitle");
    public static string MergeTitle => CoreUxText.Get("UxCode_PageCopy_MergeTitle");
    public static string SearchTitle => CoreUxText.Get("UxCode_PageCopy_SearchTitle");
    public static string SettingsTitle => CoreUxText.Get("UxCode_PageCopy_SettingsTitle");
}
