using System.Net;
using System.Net.Sockets;
using System.Text;
using NFStudio.App.Core;

var offline = new OfflineAiProvider();
var off = await offline.CompleteAsync("s", "p");
if (off.Ok) { Console.WriteLine("offline must fail"); return 1; }

var translation = await new TranslationService(new FakeAi()).TranslateAsync("正文", "English");
if (!translation.Ok || translation.Text != "translated") { Console.WriteLine("translation fake failed"); return 3; }
var listener = new TcpListener(IPAddress.Loopback, 0);
listener.Start();
var port = ((IPEndPoint)listener.LocalEndpoint).Port;
var server = Task.Run(async () =>
{
    using var client = await listener.AcceptTcpClientAsync();
    using var stream = client.GetStream();
    var buffer = new byte[64 * 1024];
    var read = await stream.ReadAsync(buffer);
    var request = Encoding.UTF8.GetString(buffer, 0, read);
    var body = "{\"choices\":[{\"message\":{\"content\":\"建议：压缩 20%\"}}]}";
    var response = $"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {Encoding.UTF8.GetByteCount(body)}\r\nConnection: close\r\n\r\n{body}";
    await stream.WriteAsync(Encoding.UTF8.GetBytes(response));
});
var config = new AiProviderConfig { BaseUrl = $"http://127.0.0.1:{port}/v1", Model = "test", ApiKey = "test-key", NetworkEnabled = true };
using var provider = new OpenAiCompatibleProvider(config);
var result = await provider.CompleteAsync("system", "prompt");
await server;
listener.Stop();
if (!result.Ok || !result.Text.Contains("压缩")) { Console.WriteLine("ai mock failed: " + result.Error); return 2; }
Console.WriteLine("ai-smoke: ok");
return 0;


sealed class FakeAi : IAiProvider
{
    public Task<AiResult> CompleteAsync(string system, string prompt, CancellationToken cancellationToken = default) =>
        Task.FromResult(new AiResult(true, "translated", ""));
}
