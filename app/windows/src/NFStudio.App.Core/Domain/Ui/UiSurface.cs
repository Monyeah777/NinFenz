namespace NFStudio.App.Core.Domain.Ui;

/// <summary>A-03：声明式界面绑定指令（控件名 → 值）。Core 产出、App 侧机械套用，不含任何 XAML 类型。</summary>
public sealed record UiText(string Control, string Text);
public sealed record UiItems(string Control, IReadOnlyList<string> Items);
public sealed record UiShown(string Control, bool Visible);
public sealed record UiEnabled(string Control, bool Enabled);
public sealed record UiSelected(string Control, int Index);

/// <summary>A-03：一页可单测的 surface；页面 code-behind 只按控件类型套用，不含展示映射/文案判断。</summary>
public sealed class UiSurface
{
    private readonly List<UiText> _texts = new();
    private readonly List<UiItems> _items = new();
    private readonly List<UiShown> _shown = new();
    private readonly List<UiEnabled> _enabled = new();
    private readonly List<UiSelected> _selected = new();

    public IReadOnlyList<UiText> Texts => _texts;
    public IReadOnlyList<UiItems> Items => _items;
    public IReadOnlyList<UiShown> Shown => _shown;
    public IReadOnlyList<UiEnabled> Enabled => _enabled;
    public IReadOnlyList<UiSelected> Selected => _selected;

    public UiSurface Text(string control, string? text) { _texts.Add(new UiText(control, text ?? "")); return this; }
    public UiSurface List(string control, IReadOnlyList<string>? items) { _items.Add(new UiItems(control, items ?? Array.Empty<string>())); return this; }
    public UiSurface Show(string control, bool visible) { _shown.Add(new UiShown(control, visible)); return this; }
    public UiSurface Enable(string control, bool enabled) { _enabled.Add(new UiEnabled(control, enabled)); return this; }
    public UiSurface Select(string control, int index) { _selected.Add(new UiSelected(control, index)); return this; }

    public string? TextOf(string control) => _texts.LastOrDefault(b => b.Control == control)?.Text;
    public IReadOnlyList<string>? ItemsOf(string control) => _items.LastOrDefault(b => b.Control == control)?.Items;
    public bool? ShownOf(string control) => _shown.LastOrDefault(b => b.Control == control)?.Visible;
    public bool? EnabledOf(string control) => _enabled.LastOrDefault(b => b.Control == control)?.Enabled;
    public int? SelectedOf(string control) => _selected.LastOrDefault(b => b.Control == control)?.Index;
}
