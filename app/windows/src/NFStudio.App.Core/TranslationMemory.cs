using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record TranslationEntry(string Source, string Target, string Language, string UpdatedAt);

/// <summary>本机翻译记忆；不联网。</summary>
public sealed class TranslationMemory
{
    private readonly string _path;
    private List<TranslationEntry> _entries;

    public TranslationMemory(string root)
    {
        Directory.CreateDirectory(root);
        _path = Path.Combine(root, "translation-memory.json");
        _entries = File.Exists(_path)
            ? JsonSerializer.Deserialize<List<TranslationEntry>>(File.ReadAllText(_path)) ?? new()
            : new();
    }

    public string? Lookup(string source, string language) =>
        _entries.FirstOrDefault(e => e.Language == language && e.Source == source)?.Target;

    public void Remember(string source, string target, string language)
    {
        _entries.RemoveAll(e => e.Language == language && e.Source == source);
        _entries.Insert(0, new TranslationEntry(source, target, language, DateTime.UtcNow.ToString("O")));
        if (_entries.Count > 500) _entries.RemoveRange(500, _entries.Count - 500);
        AtomicFile.WriteAllText(_path, JsonSerializer.Serialize(_entries, new JsonSerializerOptions { WriteIndented = true }));
    }

    public int Count => _entries.Count;
}
