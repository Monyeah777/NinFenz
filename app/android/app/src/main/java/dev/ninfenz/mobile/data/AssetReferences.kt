package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/** A6：草稿里的一条素材引用（来自块 `source_refs[].asset_id`）。 */
data class AssetRef(val draftId: String, val blockId: String, val assetId: String)

/** A6：引用体检结果——缺失引用的草稿/块，以及确实被引用的素材 id。 */
data class AssetReferenceAudit(
    val missing: List<AssetRef>,
    val referenced: Set<String>
) {
    val ok: Boolean get() = missing.isEmpty()
}

object AssetReferences {

    /** 解析一份草稿的引用；坏块/空引用跳过，不抛。 */
    fun refs(draftId: String, draft: JsonObject): List<AssetRef> {
        val blocks = draft["blocks"] as? JsonArray ?: return emptyList()
        return blocks.flatMap { element ->
            val block = element as? JsonObject ?: return@flatMap emptyList()
            val blockId = block["id"]?.jsonPrimitive?.contentOrNull ?: return@flatMap emptyList()
            val refs = block["source_refs"] as? JsonArray ?: return@flatMap emptyList()
            refs.mapNotNull { ref ->
                val obj = ref as? JsonObject ?: return@mapNotNull null
                val assetId = obj["asset_id"]?.jsonPrimitive?.contentOrNull
                    ?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                AssetRef(draftId, blockId, assetId)
            }
        }
    }

    /** 对比现有素材 id：引用不存在的素材即 missing；返回被引用集合供删除保护。 */
    fun audit(drafts: List<Pair<String, JsonObject>>, existing: Set<String>): AssetReferenceAudit {
        val all = drafts.flatMap { (id, draft) -> refs(id, draft) }
        return AssetReferenceAudit(
            missing = all.filter { it.assetId !in existing },
            referenced = all.map { it.assetId }.toSet()
        )
    }
}
