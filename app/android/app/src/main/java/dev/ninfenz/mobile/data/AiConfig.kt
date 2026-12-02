package dev.ninfenz.mobile.data

import android.content.Context

/**
 * AI 接入配置（**只在 online 变体出现**）。
 *
 * 口径：这是"自带端点"的通用接入——用户填自己的服务地址、模型名与密钥，应用只往这个地址发请求，
 * 不内置任何厂商、不上报任何遥测。密钥只存在本机私有目录（不做云同步）。
 */
data class AiConfig(
    val endpoint: String = "",
    val model: String = "",
    val apiKey: String = "",
    val temperature: Int = 7   // 0..20，除以 10 后传给服务端（整数避免浮点漂移）
) {
    val isConfigured: Boolean get() = endpoint.isNotBlank() && model.isNotBlank()

    /** 端点归一化：接受 `https://host`、`https://host/v1`、或完整 `/v1/chat/completions`。 */
    fun chatUrl(): String {
        val base = endpoint.trim().trimEnd('/')
        if (base.isEmpty()) return ""
        if (base.endsWith("/chat/completions")) return base
        if (base.endsWith("/v1")) return "$base/chat/completions"
        return "$base/v1/chat/completions"
    }

    fun temperatureValue(): Double = temperature.coerceIn(0, 20) / 10.0
}

class AiConfigStore(private val prefs: android.content.SharedPreferences) {
    constructor(context: Context) : this(context.getSharedPreferences("nf_ai", Context.MODE_PRIVATE))

    fun load(): AiConfig = AiConfig(
        endpoint = prefs.getString("endpoint", "").orEmpty(),
        model = prefs.getString("model", "").orEmpty(),
        apiKey = prefs.getString("api_key", "").orEmpty(),
        temperature = prefs.getInt("temperature", 7)
    )

    fun save(config: AiConfig) {
        prefs.edit()
            .putString("endpoint", config.endpoint.trim())
            .putString("model", config.model.trim())
            .putString("api_key", config.apiKey.trim())
            .putInt("temperature", config.temperature.coerceIn(0, 20))
            .apply()
    }

    fun clear() {
        prefs.edit().clear().apply()
    }
}
