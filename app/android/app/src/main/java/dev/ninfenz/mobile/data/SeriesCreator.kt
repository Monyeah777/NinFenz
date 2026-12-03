package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * B5 系列创建：把「一行一个输入」交给 core `series-plan`，得到 nf-series/1
 * （每个输入一个 job，state=queued）。系列只存输入与任务骨架，正文仍由执行时装配。
 */
class SeriesCreator(private val bridge: CoreBridge = Core.bridge) {
    suspend fun create(
        title: String,
        labels: List<String>,
        recipeId: String? = null,
        preset: String = "longform"
    ): Pair<JsonObject?, String?> {
        val clean = labels.map { it.trim() }.filter { it.isNotEmpty() }
        if (title.trim().isEmpty()) return Pair(null, "系列标题不能为空")
        if (clean.isEmpty()) return Pair(null, "至少一个输入")
        return try {
            val payload = buildJsonObject {
                put("title", title.trim())
                put("inputs", JsonArray(clean.map { JsonPrimitive(it) }))
                put("output_preset", preset)
                if (!recipeId.isNullOrBlank()) put("recipe_id", recipeId.trim())
            }
            val response = bridge.call("series-plan", payload)
            val error = response.error
            if (!response.ok || error != null) {
                Pair(null, "${error?.code ?: "NF-E-002"}: ${error?.message ?: "核心调用失败"}")
            } else {
                Pair(response.resultObject(), null)
            }
        } catch (t: Throwable) {
            Pair(null, t.message ?: t.javaClass.simpleName)
        }
    }
}
