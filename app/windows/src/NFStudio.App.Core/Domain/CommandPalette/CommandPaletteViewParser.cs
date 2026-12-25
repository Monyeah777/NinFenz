using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.CommandPalette;

/// <summary>A-02：MyActionsService.List 的 CoreResponse -> typed view 的唯一边界。
/// 顶层 result 不是 JSON 对象返回 null（页面用空默认值，等价旧 res null 的 ?. 访问）；
/// actions 只收对象条目，字段读取复刻旧页 to-json/trim/fallback 语义。</summary>
public static class CommandPaletteViewParser
{
    public static CommandPaletteMyActionsView? MyActions(CoreResponse response)
    {
        var root = CommandPaletteText.Root(response);
        if (root is not { } r) return null;
        var actions = new List<CommandPaletteMyActionView>();
        foreach (var item in CommandPaletteText.ArrayItems(r, "actions"))
        {
            if (item.ValueKind != JsonValueKind.Object) continue;
            actions.Add(new CommandPaletteMyActionView
            {
                Id = CommandPaletteText.Trimmed(item, "id"),
                Name = CommandPaletteText.Trimmed(item, "name"),
                Version = CommandPaletteText.RawOr(item, "version", "?"),
                StepCount = CommandPaletteText.RawOr(item, "step_count", "0"),
                WriteStepCount = CommandPaletteText.RawOr(item, "write_step_count", "0"),
                ActionDigest = CommandPaletteText.Trimmed(item, "action_digest"),
            });
        }
        return new CommandPaletteMyActionsView
        {
            Actions = actions,
            Shown = actions.Count,
            Total = CommandPaletteText.RawOr(r, "total", "0"),
            InvalidCount = CommandPaletteText.RawOr(r, "invalid_count", "0"),
            ListDigest = CommandPaletteText.Trimmed(r, "list_digest"),
        };
    }
}
