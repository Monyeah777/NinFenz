using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;
using System.Security.Cryptography;
using System.Text;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private void SetCodeMode(bool on, string path)
    {
        _codeMode = on;
        CodeLineScroll.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
        FormatCodeButton.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
        CheckCodeButton.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
        CodeLanguageText.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
        BlockText.FontFamily = new Microsoft.UI.Xaml.Media.FontFamily(on ? "Cascadia Mono, Consolas" : "Segoe UI");
        BlockText.FontSize = on ? 13 : 16;
        if (on)
        {
            _syncingCode = true;
            CodeRich.Document.SetText(Microsoft.UI.Text.TextSetOptions.None, BlockText.Text);
            _syncingCode = false;
            CodeRich.Visibility = Visibility.Visible;
            BlockText.Visibility = Visibility.Collapsed;
            DispatcherQueue.TryEnqueue(HookCodeScroll);
        }
        else
        {
            if (CodeRich.Visibility == Visibility.Visible)
            {
                CodeRich.Document.GetText(Microsoft.UI.Text.TextGetOptions.None, out var text);
                BlockText.Text = text.TrimEnd((char)13);
            }
            CodeRich.Visibility = Visibility.Collapsed;
            BlockText.Visibility = Visibility.Visible;
        }
        if (on)
        {
            var ext = Path.GetExtension(path).ToLowerInvariant();
            CodeLanguageText.Text = ext switch { ".json" => "JSON", ".py" => "Python", ".cs" => "C#", ".kt" => "Kotlin", ".rs" => "Rust", ".md" => "Markdown", _ => "text" };
        }
        UpdateLineNumbers();
        ApplyCodeHighlight();
        UpdateCodePreview();
    }

    private Microsoft.UI.Xaml.Controls.ScrollViewer? _codeScroll;

    private void HookCodeScroll()
    {
        if (_codeScroll is not null) return;
        _codeScroll = FindDescendant<Microsoft.UI.Xaml.Controls.ScrollViewer>(CodeRich);
        if (_codeScroll is not null)
            _codeScroll.ViewChanged += (_, _) => CodeLineScroll.ChangeView(null, _codeScroll.VerticalOffset, null, true);
    }

    private static T? FindDescendant<T>(Microsoft.UI.Xaml.DependencyObject root) where T : Microsoft.UI.Xaml.DependencyObject
    {
        var count = Microsoft.UI.Xaml.Media.VisualTreeHelper.GetChildrenCount(root);
        for (var i = 0; i < count; i++)
        {
            var child = Microsoft.UI.Xaml.Media.VisualTreeHelper.GetChild(root, i);
            if (child is T hit) return hit;
            var nested = FindDescendant<T>(child);
            if (nested is not null) return nested;
        }
        return null;
    }

    private void OnCodeRichChanged(object sender, RoutedEventArgs e)
    {
        if (_syncingCode || !_codeMode) return;
        CodeRich.Document.GetText(Microsoft.UI.Text.TextGetOptions.None, out var text);
        _syncingCode = true;
        BlockText.Text = text.TrimEnd((char)13);
        _syncingCode = false;
        UpdateLineNumbers();
        ApplyCodeHighlight();
    }

    private void ApplyCodeHighlight()
    {
        if (!_codeMode || CodeRich.Visibility != Visibility.Visible) return;
        CodeRich.Document.GetText(Microsoft.UI.Text.TextGetOptions.None, out var text);
        text = text.TrimEnd((char)13);
        var palette = AccessibleCodePalette.Syntax(_layout.DarkTheme);
        var baseColor = CodeRich.Foreground is Microsoft.UI.Xaml.Media.SolidColorBrush sb ? sb.Color : ToColor(AccessibleCodePalette.DefaultText(_layout.DarkTheme));
        CodeRich.Document.GetRange(0, text.Length).CharacterFormat.ForegroundColor = baseColor;
        var keyword = new HashSet<string>(StringComparer.Ordinal) { "true", "false", "null", "if", "else", "for", "while", "return", "func", "def", "class", "import", "from", "const", "let", "var", "new", "public", "private", "static", "async", "await", "try", "catch", "throw", "in", "of", "and", "or", "not" };
        var i = 0;
        while (i < text.Length)
        {
            var c = text[i];
            if (c == '"' || c == (char)39)
            {
                var j = i + 1;
                while (j < text.Length && text[j] != c) { if (text[j] == (char)92) j++; j++; }
                if (j < text.Length) j++;
                ColorRange(i, j - i, palette.String);
                i = j;
            }
            else if (c == '/' && i + 1 < text.Length && text[i + 1] == '/')
            {
                var j = text.IndexOf((char)10, i);
                if (j < 0) j = text.Length;
                ColorRange(i, j - i, palette.Comment);
                i = j;
            }
            else if (c == '#')
            {
                var j = text.IndexOf((char)10, i);
                if (j < 0) j = text.Length;
                ColorRange(i, j - i, palette.Comment);
                i = j;
            }
            else if (char.IsDigit(c))
            {
                var j = i;
                while (j < text.Length && (char.IsDigit(text[j]) || text[j] == '.')) j++;
                ColorRange(i, j - i, palette.Number);
                i = j;
            }
            else if (char.IsLetter(c) || c == '_')
            {
                var j = i;
                while (j < text.Length && (char.IsLetterOrDigit(text[j]) || text[j] == '_')) j++;
                if (keyword.Contains(text[i..j])) ColorRange(i, j - i, palette.Keyword);
                i = j;
            }
            else i++;
        }
    }

    private void ColorRange(int start, int length, string hex)
    {
        if (length <= 0) return;
        CodeRich.Document.GetRange(start, start + length).CharacterFormat.ForegroundColor = ToColor(hex);
    }

    private static Windows.UI.Color ToColor(string hex) =>
        Windows.UI.Color.FromArgb(255, Convert.ToByte(hex[1..3], 16), Convert.ToByte(hex[3..5], 16), Convert.ToByte(hex[5..7], 16));

    private void OnBlockTextChanged(object sender, TextChangedEventArgs e)
    {
        if (_body is { } draft)
        {
            _body = draft with { Text = AdeNodeDraft.EditedText(draft.Before, BlockText.Text) };
            UpdateBodyAnchor();
        }
        UpdateLineNumbers();
        UpdateCodePreview();
    }

    private void UpdateLineNumbers()
    {
        if (!_codeMode) return;
        var lines = Math.Max(1, BlockText.Text.Count(c => c == (char)10) + 1);
        var sb = new System.Text.StringBuilder();
        for (var i = 1; i <= lines; i++) sb.AppendLine(i.ToString());
        CodeLineNumbers.Text = sb.ToString();
    }

    private void UpdateCodePreview()
    {
        if (!_codeMode || CodePreview is null) return;
        CodePreview.Blocks.Clear();
        var paragraph = new Microsoft.UI.Xaml.Documents.Paragraph();
        var palette = AccessibleCodePalette.Syntax(_layout.DarkTheme);
        var text = BlockText.Text;
        var keyword = new HashSet<string>(StringComparer.Ordinal) { "true", "false", "null", "if", "else", "for", "while", "return", "func", "def", "class", "import", "from", "const", "let", "var", "new", "public", "private", "static", "async", "await", "try", "catch", "throw", "in", "of", "and", "or", "not" };
        var i = 0;
        while (i < text.Length)
        {
            var c = text[i];
            if (c == '"' || c == (char)39)
            {
                var j = i + 1;
                while (j < text.Length && text[j] != c) { if (text[j] == (char)92) j++; j++; }
                if (j < text.Length) j++;
                AddRun(paragraph, text[i..Math.Min(j, text.Length)], palette.String);
                i = j;
            }
            else if (c == '/' && i + 1 < text.Length && text[i + 1] == '/')
            {
                var j = text.IndexOf((char)10, i);
                if (j < 0) j = text.Length;
                AddRun(paragraph, text[i..j], palette.Comment);
                i = j;
            }
            else if (c == '#')
            {
                var j = text.IndexOf((char)10, i);
                if (j < 0) j = text.Length;
                AddRun(paragraph, text[i..j], palette.Comment);
                i = j;
            }
            else if (char.IsDigit(c))
            {
                var j = i;
                while (j < text.Length && (char.IsDigit(text[j]) || text[j] == '.')) j++;
                AddRun(paragraph, text[i..j], palette.Number);
                i = j;
            }
            else if (char.IsLetter(c) || c == '_')
            {
                var j = i;
                while (j < text.Length && (char.IsLetterOrDigit(text[j]) || text[j] == '_')) j++;
                var word = text[i..j];
                AddRun(paragraph, word, keyword.Contains(word) ? palette.Keyword : null);
                i = j;
            }
            else
            {
                AddRun(paragraph, c.ToString(), null);
                i++;
            }
        }
        CodePreview.Blocks.Add(paragraph);
    }

    private static void AddRun(Microsoft.UI.Xaml.Documents.Paragraph paragraph, string text, string? color)
    {
        var run = new Microsoft.UI.Xaml.Documents.Run { Text = text };
        if (color is not null) run.Foreground = new Microsoft.UI.Xaml.Media.SolidColorBrush(ToColor(color));
        paragraph.Inlines.Add(run);
    }

    private void OnCheckCode(object sender, RoutedEventArgs e)
    {
        if (!_codeMode) return;
        var lang = CodeLanguageText.Text;
        var check = NFStudio.App.Core.WorkbenchCodeOps.Check(lang, BlockText.Text);
        SetStatus(UxText.Format("UxCode_WorkbenchCode_CheckFormat", check.Message));
    }

    private void OnFormatCode(object sender, RoutedEventArgs e)
    {
        if (!_codeMode) return;
        try
        {
            if (CodeRich.Visibility == Visibility.Visible)
            {
                CodeRich.Document.GetText(Microsoft.UI.Text.TextGetOptions.None, out var richText);
                BlockText.Text = richText.TrimEnd((char)13);
            }
            var formatted = WorkbenchJsonBoundary.FormatJson(BlockText.Text);
            if (formatted is not null)
            {
                BlockText.Text = formatted;
                SetStatus(UxText.Get("UxCode_WorkbenchCode_FormattedJson"));
            }
        }
        catch (Exception ex)
        {
            SetStatus(UxText.Format("UxCode_WorkbenchCode_FormatFailedFormat", ex.Message));
        }
    }

}
