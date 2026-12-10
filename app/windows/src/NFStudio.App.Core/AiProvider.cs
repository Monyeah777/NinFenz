using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record AiResult(bool Ok, string Text, string Error);

public sealed class AiProviderConfig
{
    public string BaseUrl { get; set; } = "";
    public string Model { get; set; } = "";
    public string ApiKey { get; set; } = "";
    public bool NetworkEnabled { get; set; }
    public bool IsConfigured => NetworkEnabled && BaseUrl.Length > 0 && Model.Length > 0;
}

public interface IAiProvider
{
    Task<AiResult> CompleteAsync(string system, string prompt, CancellationToken cancellationToken = default);
}

/// <summary>默认离线：不联网、不伪造建议。</summary>
public sealed class OfflineAiProvider : IAiProvider
{
    public Task<AiResult> CompleteAsync(string system, string prompt, CancellationToken cancellationToken = default) =>
        Task.FromResult(new AiResult(false, "", "未启用 AI。到 Settings 配置 API 后才联网；离线模式不生成建议。"));
}

/// <summary>用户显式配置后的 OpenAI-compatible chat completions 适配器。</summary>
public sealed class OpenAiCompatibleProvider : IAiProvider, IDisposable
{
    private readonly AiProviderConfig _config;
    private readonly HttpClient _http;

    public OpenAiCompatibleProvider(AiProviderConfig config, HttpMessageHandler? handler = null)
    {
        _config = config;
        _http = handler is null ? new HttpClient() : new HttpClient(handler);
        _http.Timeout = TimeSpan.FromSeconds(30);
    }

    public async Task<AiResult> CompleteAsync(string system, string prompt, CancellationToken cancellationToken = default)
    {
        if (!_config.IsConfigured)
            return new AiResult(false, "", "AI 未配置或网络未启用。");
        var url = _config.BaseUrl.TrimEnd('/') + "/chat/completions";
        var payload = new
        {
            model = _config.Model,
            messages = new[]
            {
                new { role = "system", content = system },
                new { role = "user", content = prompt }
            },
            temperature = 0.2,
            stream = false
        };
        using var request = new HttpRequestMessage(HttpMethod.Post, url)
        {
            Content = new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json")
        };
        if (_config.ApiKey.Length > 0)
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", _config.ApiKey);
        try
        {
            using var response = await _http.SendAsync(request, cancellationToken);
            var body = await response.Content.ReadAsStringAsync(cancellationToken);
            if (!response.IsSuccessStatusCode)
                return new AiResult(false, "", $"AI HTTP {(int)response.StatusCode}: {body[..Math.Min(240, body.Length)]}");
            using var doc = JsonDocument.Parse(body);
            var text = doc.RootElement.GetProperty("choices")[0].GetProperty("message").GetProperty("content").GetString() ?? "";
            return new AiResult(true, text, "");
        }
        catch (OperationCanceledException)
        {
            return new AiResult(false, "", "AI 请求超时/已取消。");
        }
        catch (Exception ex)
        {
            return new AiResult(false, "", "AI 请求失败：" + ex.Message);
        }
    }

    public void Dispose() => _http.Dispose();
}
