package dev.ninfenz.mobile.data

import java.security.MessageDigest
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/** 一个块的规范摘要（A4 的块级 Merkle 叶）。 */
data class BlockHash(val blockId: String, val digest: String)

/**
 * 块级 Merkle 根（A4 L5）：叶 = 每个块的 canonical 摘要，根 = sha256(按块顺序拼接)。
 * 任一块变 → 叶变 → 根变；顺序变也会变（顺序是文档结构的一部分）。
 */
object DraftBlockHashes {

    suspend fun leaves(
        draft: JsonObject,
        digest: suspend (JsonObject) -> String
    ): List<BlockHash> {
        val blocks = draft["blocks"] as? JsonArray ?: return emptyList()
        return blocks.mapNotNull { element ->
            val block = element as? JsonObject ?: return@mapNotNull null
            val id = block["id"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            BlockHash(id, digest(block))
        }
    }

    fun merkleRoot(leaves: List<BlockHash>): String {
        val joined = leaves.joinToString("\n") { it.digest }
        return MessageDigest.getInstance("SHA-256")
            .digest(joined.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }

    /** 根相同 ⇔ 块集合与顺序一致（摘要碰撞除外）；用于快速判断“改没改”。 */
    fun sameRoot(a: List<BlockHash>, b: List<BlockHash>): Boolean = merkleRoot(a) == merkleRoot(b)
}
