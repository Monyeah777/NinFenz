package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * B6 多稿合并：把两份独立草稿合成一份新草稿。
 *
 * 复用 core `draft-merge`（三路）：base 用一条空段落占位（两份草稿没有共同祖先，
 * 空 base 让同 id 不同文成显式冲突而不是静默覆盖），ours=当前稿，theirs=另一稿。
 * 产物是新草稿，两份原稿都不动。
 */
object DraftMerger {
    private const val BASE_ID = "d_merge_base"
    private const val BASE_BLOCK = "b_base"

    fun baseDraft(ours: JsonObject): JsonObject = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", BASE_ID)
        put("title", ours["title"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() } ?: "merge")
        put("lang", ours["lang"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() } ?: "zh")
        put(
            "blocks",
            JsonArray(
                listOf(
                    buildJsonObject {
                        put("id", BASE_BLOCK)
                        put("type", "paragraph")
                        put("text", "")
                    }
                )
            )
        )
        put("digest", "0".repeat(64))
    }

    /** 返回合并结果（已落盘的新草稿）；错误在 second。 */
    suspend fun merge(
        store: DraftStore,
        ours: JsonObject,
        theirs: JsonObject
    ): Pair<MergeResult?, String?> = try {
        val result = MergeResult.parse(store.merge(baseDraft(ours), ours, theirs))
        store.save(result.draft)
        Pair(result, null)
    } catch (t: Throwable) {
        Pair(null, t.message ?: t.javaClass.simpleName)
    }
}

/**
 * B6 重复段落提示：规范化（去首尾空白、压缩空白）后相同且长度达到阈值的正文块，
 * 后出现的块指回第一处。纯函数，供编辑器内联提示与定位。
 */
object DuplicateParagraphs {
    const val MIN_CHARS = 20

    fun duplicates(blocks: List<JsonObject>): Map<String, String> {
        val firstByText = mutableMapOf<String, String>()
        val result = mutableMapOf<String, String>()
        for (block in blocks) {
            val type = block.type()
            if (type !in setOf("paragraph", "quote", "list")) continue
            val text = normalize(block.textOrNull("text").orEmpty())
            if (text.length < MIN_CHARS) continue
            val first = firstByText[text]
            if (first == null) {
                firstByText[text] = block.blockId()
            } else {
                result[block.blockId()] = first
            }
        }
        return result
    }

    fun normalize(text: String): String = text.trim().replace(Regex("\\s+"), " ")
}
