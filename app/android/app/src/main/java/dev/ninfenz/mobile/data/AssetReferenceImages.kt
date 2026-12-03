package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/**
 * A6 引用态图片 → 可导出形态：把带 source_refs 的 image 块展开成 data-URI markdown。
 * 素材缺失/超限/空字节时**保持原块**（宁可导出 alt 文本，也不写坏 markdown）。
 */
object AssetReferenceImages {
    fun expand(blocks: List<JsonObject>, store: AssetStore): List<JsonObject> = blocks.map { block ->
        val type = (block["type"] as? JsonPrimitive)?.contentOrNull
        if (type != "image") return@map block
        val assetId = ((block["source_refs"] as? JsonArray)?.firstOrNull() as? JsonObject)
            ?.get("asset_id")?.jsonPrimitive?.contentOrNull
            ?: return@map block
        val asset = store.get(assetId) ?: return@map block
        val (markdown, _) = AssetImageResolver.embed(store, asset)
        if (markdown == null) return@map block
        JsonObject(block.toMutableMap().apply { this["text"] = JsonPrimitive(markdown) })
    }
}
