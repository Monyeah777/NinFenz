package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/** A6 导出的纯逻辑：装配稿 + 引用图片 → 最终 markdown（图片追加文末，无图原样返回）。 */
object DraftExport {
    fun withReferenceImages(markdown: String, blocks: List<JsonObject>, store: AssetStore): String {
        val images = AssetReferenceImages.expand(blocks, store)
            .filter { (it["type"] as? kotlinx.serialization.json.JsonPrimitive)?.content == "image" }
            .mapNotNull { block ->
                (block["text"] as? kotlinx.serialization.json.JsonPrimitive)?.content
                    ?.takeIf { it.startsWith("![") }
            }
        return if (images.isEmpty()) markdown else markdown + "\n\n" + images.joinToString("\n\n")
    }
}
