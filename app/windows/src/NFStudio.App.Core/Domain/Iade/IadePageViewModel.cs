namespace NFStudio.App.Core.Domain.Iade;

/// <summary>A-02：IadePage 的 typed 状态（取代旧 `List<对象> _documents/_blocks/_annotations/_hits`）。
/// 保存当前文档列表、当前打开文档的语义块/标注、最近一页搜索命中；查找方法保留旧 FindIndex/FirstOrDefault 语义。
/// 不接触 JSON 或 XAML、不发服务调用、不保留原始响应。</summary>
public sealed class IadePageViewModel
{
    private readonly List<IadeDocumentView> _documents = new();
    private readonly List<IadeBlockView> _blocks = new();
    private readonly List<IadeAnnotationView> _annotations = new();
    private readonly List<IadeHitView> _hits = new();

    public IReadOnlyList<IadeDocumentView> Documents => _documents;
    public IReadOnlyList<IadeBlockView> Blocks => _blocks;
    public IReadOnlyList<IadeAnnotationView> Annotations => _annotations;
    public IReadOnlyList<IadeHitView> Hits => _hits;

    /// <summary>旧 Refresh：_documents.Clear + 逐个 Add（只含对象项）。</summary>
    public void AcceptDocuments(IReadOnlyList<IadeDocumentView> documents)
    {
        ArgumentNullException.ThrowIfNull(documents);
        _documents.Clear();
        _documents.AddRange(documents);
    }

    /// <summary>旧 OnDocSelected：同时清空并替换 blocks 与 annotations 两个列表。</summary>
    public void AcceptOpen(IadeOpenView open)
    {
        ArgumentNullException.ThrowIfNull(open);
        _blocks.Clear();
        _blocks.AddRange(open.Blocks);
        _annotations.Clear();
        _annotations.AddRange(open.Annotations);
    }

    /// <summary>旧 LoadSearchPage：先 `_hits.Clear()`，成功后逐条添加当前页命中。</summary>
    public void AcceptHits(IReadOnlyList<IadeHitView> hits)
    {
        ArgumentNullException.ThrowIfNull(hits);
        _hits.Clear();
        _hits.AddRange(hits);
    }

    public void ClearHits() => _hits.Clear();

    /// <summary>旧 `_documents.FirstOrDefault(d => d["id"]?.GetValue&lt;string&gt;() == id)`（用于重命名当前名）。</summary>
    public IadeDocumentView? FindDocument(string id) => _documents.FirstOrDefault(d => d.Id == id);

    /// <summary>旧 `_documents.FindIndex(d => d["id"]?.GetValue&lt;string&gt;() == id)`。</summary>
    public int FindDocumentIndex(string id) => _documents.FindIndex(d => d.Id == id);

    /// <summary>旧 `_blocks.FindIndex(b => b["id"]?.GetValue&lt;string&gt;() == id)`。</summary>
    public int FindBlockIndex(string id) => _blocks.FindIndex(b => b.Id == id);

    public void Clear()
    {
        _documents.Clear();
        _blocks.Clear();
        _annotations.Clear();
        _hits.Clear();
    }
}
