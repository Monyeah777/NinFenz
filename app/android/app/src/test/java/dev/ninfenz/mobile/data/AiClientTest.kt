package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import kotlinx.coroutines.runBlocking
import org.junit.Test

/** AI 客户端：URL 归一化、请求体、错误映射——都不打真实网络。 */
class AiClientTest {

    private class Fake(
        val response: AiTransport.Response
    ) : AiTransport {
        var lastUrl: String? = null
        var lastBody: String? = null
        var lastHeaders: Map<String, String> = emptyMap()
        override fun post(url: String, headers: Map<String, String>, body: String): AiTransport.Response {
            lastUrl = url
            lastHeaders = headers
            lastBody = body
            return response
        }
    }

    private fun ok(content: String) = AiTransport.Response(
        200,
        """{"choices":[{"message":{"role":"assistant","content":"$content"}}]}"""
    )

    private fun config(endpoint: String = "https://host.example", key: String = "sk-x") =
        AiConfig(endpoint = endpoint, model = "m-1", apiKey = key)

    @Test
    fun chatUrlNormalizesThreeShapes() {
        assertEquals("https://h/v1/chat/completions", AiConfig(endpoint = "https://h").chatUrl())
        assertEquals("https://h/v1/chat/completions", AiConfig(endpoint = "https://h/v1").chatUrl())
        assertEquals("https://h/v1/chat/completions", AiConfig(endpoint = "https://h/v1/").chatUrl())
        assertEquals("https://h/v1/chat/completions", AiConfig(endpoint = "https://h/v1/chat/completions").chatUrl())
        assertEquals("", AiConfig(endpoint = "  ").chatUrl())
    }

    @Test
    fun sendsModelMessagesAndBearerKey() = runBlocking {
        val fake = Fake(ok("你好"))
        val result = AiClient(fake).chat(config(), listOf(AiMessage("user", "写一段")))
        assertTrue(result.isSuccess)
        assertEquals("你好", result.getOrNull())
        assertEquals("https://host.example/v1/chat/completions", fake.lastUrl)
        assertTrue(fake.lastHeaders["Authorization"] == "Bearer sk-x")
        val body = fake.lastBody.orEmpty()
        assertTrue(body.contains("\"model\":\"m-1\""))
        assertTrue(body.contains("\"role\":\"user\""))
        assertTrue(body.contains("写一段"))
    }

    @Test
    fun emptyKeyMeansNoAuthorizationHeader() = runBlocking {
        val fake = Fake(ok("x"))
        AiClient(fake).chat(config(key = ""), listOf(AiMessage("user", "hi")))
        assertTrue(fake.lastHeaders["Authorization"] == null)
    }

    @Test
    fun unconfiguredFailsBeforeNetwork() = runBlocking {
        val fake = Fake(ok("x"))
        val result = AiClient(fake).chat(AiConfig(), listOf(AiMessage("user", "hi")))
        assertTrue(result.isFailure)
        assertEquals("NF-E-003", (result.exceptionOrNull() as AiFailure).code)
        assertEquals(null, fake.lastUrl)
    }

    @Test
    fun non2xxMapsToIoErrorWithStatus() = runBlocking {
        val fake = Fake(AiTransport.Response(401, "unauthorized"))
        val result = AiClient(fake).chat(config(), listOf(AiMessage("user", "hi")))
        val failure = result.exceptionOrNull() as AiFailure
        assertEquals("NF-E-004", failure.code)
        assertTrue(failure.message.orEmpty().contains("401"))
        assertTrue(failure.fix.contains("密钥"))
    }

    @Test
    fun garbageResponseIsParseError() = runBlocking {
        val fake = Fake(AiTransport.Response(200, "{\"nope\":true}"))
        val result = AiClient(fake).chat(config(), listOf(AiMessage("user", "hi")))
        assertEquals("NF-E-002", (result.exceptionOrNull() as AiFailure).code)
    }

    @Test
    fun transportExceptionIsIoError() = runBlocking {
        val failing = object : AiTransport {
            override fun post(url: String, headers: Map<String, String>, body: String): AiTransport.Response =
                throw java.io.IOException("no route")
        }
        val result = AiClient(failing).chat(config(), listOf(AiMessage("user", "hi")))
        assertEquals("NF-E-004", (result.exceptionOrNull() as AiFailure).code)
    }
}
