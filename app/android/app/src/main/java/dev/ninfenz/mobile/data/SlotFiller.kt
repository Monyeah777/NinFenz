package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** B2 一条自动填槽结果：槽位 + 置信度 + 取自哪个块。 */
data class SlotFill(
    val slotId: String,
    val slotName: String,
    val confidence: Int,
    val fromTitle: String,
    val text: String
)

data class SlotFillResult(
    val fills: List<SlotFill>,
    val coverage: Int,
    val exceptions: Int
) {
    /** B2 验收：80% 槽位可自动填。 */
    val accepted: Boolean get() = coverage >= 80
}

/**
 * B2 智能填槽：`zero-slice` 把素材映射到 spec 槽位；
 * 文本取自本地块（按 from_index），置信度来自 core。
 */
class SlotFiller(private val bridge: CoreBridge = Core.bridge) {
    suspend fun fill(
        blocks: List<JsonObject>,
        spec: JsonObject? = null
    ): SlotFillResult {
        val text = blocks.joinToString("\n\n") { b ->
            (b["text"] as? JsonPrimitive)?.contentOrNull.orEmpty()
        }
        val payload = buildJsonObject {
            put("text", text)
            if (spec != null) put("spec", spec)
        }
        val result = call("zero-slice", payload)
        val mappings = result["mappings"] as? JsonArray ?: JsonArray(emptyList())
        val fills = mappings.mapNotNull { element ->
            val m = element as? JsonObject ?: return@mapNotNull null
            val slotId = m["to_id"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            val index = m["from_index"]?.jsonPrimitive?.contentOrNull?.toIntOrNull() ?: -1
            SlotFill(
                slotId = slotId,
                slotName = m["to_name"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                confidence = m["confidence"]?.jsonPrimitive?.contentOrNull?.toIntOrNull() ?: 0,
                fromTitle = m["from_title"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                text = blocks.getOrNull(index)?.let { (it["text"] as? JsonPrimitive)?.contentOrNull }.orEmpty()
            )
        }
        // 没有取到块文本的映射不算「已填」，避免空槽被当成自动填成功。
        val usable = fills.filter { it.text.isNotBlank() }
        val declaredSlots = (spec?.get("slots") as? JsonArray)?.size ?: 0
        val coreCoverage = result["coverage"]?.jsonPrimitive?.contentOrNull?.toIntOrNull() ?: 0
        // 有显式槽位时按「有效填槽 / 槽位总数」重算，避免 core 覆盖率与可见结果不一致。
        val coverage = if (declaredSlots > 0) {
            (usable.size * 100 / declaredSlots).coerceIn(0, 100)
        } else {
            coreCoverage
        }
        return SlotFillResult(
            fills = usable,
            coverage = coverage,
            exceptions = (result["exceptions"] as? JsonArray)?.size ?: 0
        )
    }

    private suspend fun call(op: String, payload: JsonObject): JsonObject {
        val response: CoreResponse = bridge.call(op, payload)
        val error = response.error
        if (!response.ok || error != null) {
            throw IllegalStateException("${error?.code ?: "NF-E-002"}: ${error?.message ?: "核心调用失败"}")
        }
        return response.resultObject() ?: error("核心响应缺 result object")
    }
}
