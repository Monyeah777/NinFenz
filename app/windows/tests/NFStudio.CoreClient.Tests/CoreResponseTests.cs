using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using Xunit;

namespace NFStudio.CoreClient.Tests;

public sealed class CoreResponseTests
{
    [Fact]
    public void ParsesErrorEnvelope()
    {
        var response = CoreResponse.Parse("""
        {"ok":false,"exit":2,"result":null,"error":{"code":"NF-E-003","message":"bad","fix":"fix it","exit":2}}
        """);
        Assert.False(response.Ok);
        Assert.Equal(2, response.Exit);
        Assert.Equal("NF-E-003", response.Error?.Code);
    }

    [Fact]
    public void ParsesOkEnvelope()
    {
        var response = CoreResponse.Parse("""
        {"ok":true,"exit":0,"result":{"id":"x"},"error":null}
        """);
        Assert.True(response.Ok);
        Assert.Equal("x", response.Result?["id"]?.GetValue<string>());
    }
}
