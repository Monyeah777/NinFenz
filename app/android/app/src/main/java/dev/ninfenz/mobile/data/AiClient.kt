package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreError
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 一条对话消息（只用于 AI 接入，不进项目数据）。 */
data class AiMessage(val role: String, val content: String)

/** HTTP 传输层抽出来：单测注入假实现，不需要真网络。 */
interface AiTransport {
    class Response(val code: Int, val body: String)
    fun post(url: String, headers: Map<String, String>, body: String): Response
}

/** 默认实现：HttpURLConnection（零依赖，Android 自带）。 */
object HttpAiTransport : AiTransport {
    override fun post(url: String, headers: Map<String, String>, body: String): AiTransport.Response {
        val conn = (java.net.URL(url).openConnection() as java.net.HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = 20_000
            readTimeout = 120_000
            doOutput = true
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            headers.forEach { (k, v) -> setRequestProperty(k, v) }
        }
        try {
            conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.use { String(it.readBytes(), Charsets.UTF_8) }.orEmpty()
            return AiTransport.Response(code, text)
        } finally {
            conn.disconnect()
        }
    }
}

/**
 * 兼容通用聊天补全协议的客户端（`/v1/chat/completions`）。
 *
 * 错误映射沿用既有错误码，不新增：
 * - 配置不完整 → `NF-E-003`（用法）
 * - 网络/传输失败或非 2xx → `NF-E-004`（IO），消息里带状态码
 * - 响应不是预期结构 → `NF-E-002`（解析）
 */
class AiClient(
    private val transport: AiTransport = HttpAiTransport,
    private val dispatcher: kotlinx.coroutines.CoroutineDispatcher = kotlinx.coroutines.Dispatchers.IO
) {

    /**
     * 注意：必须 `suspend` 且在 IO 上发请求。第一版是同步方法，真机直接抛
     * `NetworkOnMainThreadException`——JVM 单测看不出来（没有 Android 的主线程网络检查）。
     */
    suspend fun chat(config: AiConfig, messages: List<AiMessage>): Result<String> {
        if (!config.isConfigured) {
            return Result.failure(
                AiFailure("NF-E-003", "AI 接口未配置（端点与模型必填）", "在设置里填端点与模型后再试")
            )
        }
        val url = config.chatUrl()
        val payload = buildJsonObject {
            put("model", config.model.trim())
            put("temperature", config.temperatureValue())
            put("messages", buildJsonArray {
                messages.forEach { m ->
                    add(buildJsonObject { put("role", m.role); put("content", m.content) })
                }
            })
        }.toString()

        val headers = buildMap {
            put("Accept", "application/json")
            if (config.apiKey.isNotBlank()) put("Authorization", "Bearer ${config.apiKey.trim()}")
        }

        val response = try {
            kotlinx.coroutines.withContext(dispatcher) { transport.post(url, headers, payload) }
        } catch (t: Throwable) {
            return Result.failure(
                AiFailure("NF-E-004", "连不上 AI 接口：${t.message ?: t.javaClass.simpleName}", "检查端点地址与网络")
            )
        }

        if (response.code !in 200..299) {
            val hint = when (response.code) {
                401, 403 -> "密钥无效或没有权限"
                404 -> "端点路径不对（常见是少了 /v1）"
                429 -> "触发限流，稍后再试"
                in 500..599 -> "服务端错误，稍后再试"
                else -> "检查端点、模型名与密钥"
            }
            return Result.failure(AiFailure("NF-E-004", "AI 接口返回 ${response.code}：$hint", hint))
        }

        val content = runCatching {
            Json.parseToJsonElement(response.body).jsonObject["choices"]!!
                .jsonArray[0].jsonObject["message"]!!.jsonObject["content"]!!.jsonPrimitive.content
        }.getOrNull()
        if (content.isNullOrBlank()) {
            return Result.failure(
                AiFailure("NF-E-002", "AI 响应里没有可读文本", "确认端点兼容 /v1/chat/completions 协议")
            )
        }
        return Result.success(content)
    }
}

/** AI 失败：与 `CoreError` 同形，UI 只有一条错误渲染路径。 */
class AiFailure(val code: String, message: String, val fix: String) : Exception(message) {
    fun toCoreError(): CoreError = CoreError(code, message.orEmpty(), fix, null, 1)
}
