using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>服务层共享的核心调用入口（原 38 份本地 Call 包装的收敛点）。</summary>
internal static class CoreClientExtensions
{
    public static CoreResponse CallOp(this CoreNative client, string op, JsonObject req) => client.Call(op, req);
}
