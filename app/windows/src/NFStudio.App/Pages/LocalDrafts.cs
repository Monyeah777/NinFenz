using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

// Only field editors explicitly provided by the owner. Never restore into another source revision.
internal sealed class LocalDrafts
{
    private readonly Dictionary<string, (string[] Base, string[] Draft)> _saved = new();
    private Control[] _controls = Array.Empty<Control>();
    private string[] _original = Array.Empty<string>();
    private string? _current;

    private static string Value(Control source) => source switch
    {
        TextBox text => text.Text,
        ComboBox combo => combo.SelectedIndex.ToString(),
        CheckBox check => check.IsChecked == true ? "1" : "0",
        _ => ""
    };

    public void Leave()
    {
        if (_current == null) return;
        var raw = _controls.Select(Value).ToArray();
        if (!raw.SequenceEqual(_original)) _saved[_current] = (_original, raw);
        else _saved.Remove(_current);
        _current = null;
    }

    public bool Enter(string key, params Control[] controls)
    {
        _current = key;
        _controls = controls;
        _original = controls.Select(Value).ToArray();
        if (!_saved.TryGetValue(key, out var old) || !_original.SequenceEqual(old.Base)) return false;
        for (int i = 0; i < controls.Length; i++)
        {
            var value = old.Draft[i];
            switch (controls[i])
            {
                case TextBox text: text.Text = value; break;
                case ComboBox combo when int.TryParse(value, out var index): combo.SelectedIndex = index; break;
                case CheckBox check: check.IsChecked = value == "1"; break;
            }
        }
        return true;
    }

    public void Accept()
    {
        if (_current == null) return;
        _saved.Remove(_current);
        _original = _controls.Select(Value).ToArray();
    }
}
