package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/**
 * A6 引用态图片 → 可导出形态：把带 source_refs 的 image 块展开成 data-URI markdown。
 * 素材缺失/超限/空字节时**保持原块**（宁可导出 alt 文本，也不写坏 markdown），
 * 并把这类块计入 `skipped`，让上层能把「少了几张图」告诉用户。
 */
object AssetReferenceImages {
    data class ExpandStats(
        val blocks: List<JsonObject>,
        val skipped: Int,
        val skippedNames: List<String> = emptyList()
    )

    fun expand(blocks: List<JsonObject>, store: AssetStore): List<JsonObject> =
        expandWithStats(blocks, store).blocks

    fun expandWithStats(blocks: List<JsonObject>, store: AssetStore): ExpandStats {
        var skipped = 0
        val skippedNames = mutableListOf<String>()
        val out = blocks.map { block ->
            val type = (block["type"] as? JsonPrimitive)?.contentOrNull
            if (type != "image") return@map block
            val assetId = ((block["source_refs"] as? JsonArray)?.firstOrNull() as? JsonObject)
                ?.get("asset_id")?.jsonPrimitive?.contentOrNull
                ?: return@map block
            val asset = store.get(assetId)
            if (asset == null) {
                skipped++
                if (assetId !in skippedNames) skippedNames += assetId
                return@map block
            }
            val (markdown, _) = AssetImageResolver.embed(store, asset)
            if (markdown == null) {
                skipped++
                if (asset.name !in skippedNames) skippedNames += asset.name
                return@map block
            }
            JsonObject(block.toMutableMap().apply { this["text"] = JsonPrimitive(markdown) })
        }
        return ExpandStats(out, skipped, skippedNames)
    }
}
