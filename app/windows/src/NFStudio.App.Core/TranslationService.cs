namespace NFStudio.App.Core;

/// <summary>可选翻译：调用用户配置的 AI provider；默认离线不工作。</summary>
public sealed class TranslationService
{
    private readonly IAiProvider _provider;

    public TranslationService(IAiProvider provider) => _provider = provider;

    public Task<AiResult> TranslateAsync(string text, string targetLanguage, CancellationToken cancellationToken = default)
    {
        if (string.IsNullOrWhiteSpace(text))
            return Task.FromResult(new AiResult(false, "", CoreUxText.Get("UxCode_Translate_EmptyInputError")));
        var prompt = "把下面文本翻译成 " + targetLanguage + "，保留专有名词与 Markdown 结构；只返回译文。\n\n" + text;
        return _provider.CompleteAsync("你是翻译助手；不执行工具，不添加解释。", prompt, cancellationToken);
    }
}
