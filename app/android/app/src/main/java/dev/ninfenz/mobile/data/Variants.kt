package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** 一个变体形态（summary/qa/cards/report/outline/long）的只读结果。 */
data class DraftVariant(
    val id: String,
    val kind: String,
    val title: String,
    val blocks: List<JsonObject>,
    val chars: Int
)

/** 变体集的解析与默认形态；形态白名单与 core `variant-build` 一致。 */
object VariantOps {
    val FORMS = listOf("summary", "qa", "cards", "report", "outline", "long")
    val DEFAULT_FORMS = listOf("summary", "qa", "cards")

    fun parse(variantSet: JsonObject): List<DraftVariant> {
        val arr = variantSet["variants"] as? JsonArray ?: return emptyList()
        return arr.mapNotNull { element ->
            val obj = element as? JsonObject ?: return@mapNotNull null
            val kind = obj["kind"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            val title = obj["title"]?.jsonPrimitive?.contentOrNull?.trim().orEmpty()
            if (title.isEmpty()) return@mapNotNull null
            DraftVariant(
                id = obj["id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                kind = kind,
                title = title,
                blocks = (obj["blocks"] as? JsonArray)?.mapNotNull { it as? JsonObject } ?: emptyList(),
                chars = obj["chars"]?.jsonPrimitive?.intOrNull ?: 0
            )
        }
    }

    /** 变体预览：前 n 块的纯文本（跳过分隔线/图片等无文本块）。 */
    fun preview(variant: DraftVariant, limit: Int = 3): List<String> =
        variant.blocks
            .map { (it["text"] as? JsonPrimitive)?.contentOrNull.orEmpty().trim() }
            .filter { it.isNotEmpty() }
            .take(limit)

    fun plainText(variant: DraftVariant): String =
        variant.blocks.joinToString("\n\n") {
            (it["text"] as? JsonPrimitive)?.contentOrNull.orEmpty()
        }.trim()
}
