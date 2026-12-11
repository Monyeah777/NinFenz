package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** A12 跨草稿查找的输入文档（父级在 IO 线程读好再传进来，纯函数不碰磁盘）。 */
data class CrossDraftDoc(val id: String, val title: String, val blocks: List<JsonObject>)

/** 一处跨草稿命中：草稿 + 块 + 首个匹配的上下文片段 + 该块内的匹配次数。 */
data class CrossDraftHit(
    val draftId: String,
    val draftTitle: String,
    val blockId: String,
    val snippet: String,
    val count: Int
)

/** 结果来源：core 全文检索 / Android 离线回退（UI 必须显示出来，不能静默）。 */
enum class SearchSource { CORE, OFFLINE }

data class CrossDraftResult(
    val hits: List<CrossDraftHit>,
    val draftCount: Int,
    val totalHits: Int,
    val truncated: Boolean,
    val source: SearchSource = SearchSource.OFFLINE
) {
    val empty: Boolean get() = hits.isEmpty()
}

/**
 * A12 跨草稿查找：复用 [FindReplace.pattern]，因此 regex/wholeWord/ignoreCase 语义
 * 与单文档查找完全一致；按「草稿顺序 → 块顺序」出结果，最多 [MAX_HITS] 条并标记截断。
 */
object CrossDraftSearch {
    const val MAX_HITS = 50

    fun search(
        docs: List<CrossDraftDoc>,
        query: String,
        regex: Boolean = false,
        ignoreCase: Boolean = true,
        wholeWord: Boolean = false,
        limit: Int = MAX_HITS
    ): CrossDraftResult {
        val re = FindReplace.pattern(query, regex, ignoreCase, wholeWord)
            ?: return CrossDraftResult(emptyList(), 0, 0, false)
        val hits = mutableListOf<CrossDraftHit>()
        var total = 0
        var dropped = false
        for (doc in docs) {
            for (block in doc.blocks) {
                val text = block.textOrNull("text") ?: continue
                val matches = re.findAll(text).toList()
                if (matches.isEmpty()) continue
                total += matches.size
                if (hits.size >= limit) {
                    dropped = true
                    continue
                }
                val first = matches.first()
                val start = first.range.first
                val end = first.range.last + 1
                val from = (start - 20).coerceAtLeast(0)
                val to = (end + 20).coerceAtMost(text.length)
                hits += CrossDraftHit(
                    draftId = doc.id,
                    draftTitle = doc.title,
                    blockId = block.blockId(),
                    snippet = text.substring(from, to).replace("\n", " ").trim(),
                count = matches.size
                )
            }
        }
        return CrossDraftResult(
            hits = hits,
            draftCount = hits.map { it.draftId }.distinct().size,
            totalHits = total,
            truncated = dropped
        )
    }

    /**
     * D2：优先走 core `fulltext-search`（词级 AND 检索 + 相关性排序）。
     * core 不可用/返回形状不对，或查询用到了 core 不支持的 regex/wholeWord 时，
     * 回退到本文件的离线子串检索，并在 [CrossDraftResult.source] 标记 OFFLINE。
     */
    suspend fun viaCore(
        bridge: CoreBridge,
        docs: List<CrossDraftDoc>,
        query: String,
        regex: Boolean = false,
        ignoreCase: Boolean = true,
        wholeWord: Boolean = false,
        limit: Int = MAX_HITS
    ): CrossDraftResult {
        if (query.isBlank() || docs.isEmpty() || regex || wholeWord) {
            return search(docs, query, regex, ignoreCase, wholeWord, limit)
        }
        val core = runCatching { queryCore(bridge, docs, query, limit) }.getOrNull()
            ?: return search(docs, query, regex, ignoreCase, wholeWord, limit)
        return core ?: search(docs, query, regex, ignoreCase, wholeWord, limit)
    }

    private suspend fun queryCore(
        bridge: CoreBridge,
        docs: List<CrossDraftDoc>,
        query: String,
        limit: Int
    ): CrossDraftResult? {
        val payload = buildJsonObject {
            put("query", query)
            put("limit", limit)
            put("documents", JsonArray(docs.map { doc ->
                buildJsonObject {
                    put("id", doc.id)
                    put("title", doc.title)
                    put("text", doc.blocks.joinToString(" ") { it.textOrNull("text").orEmpty() })
                }
            }))
        }
        val response = bridge.call("fulltext-search", payload)
        val result = response.resultObject() ?: return null
        if (!response.ok || result["schema"]?.jsonPrimitive?.contentOrNull != "nf-search/1") return null
        val hitsJson = result["hits"] as? JsonArray ?: return null
        val byId = docs.associateBy { it.id }
        val hits = hitsJson.mapNotNull { element ->
            val hit = element as? JsonObject ?: return@mapNotNull null
            val id = hit["id"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            val doc = byId[id] ?: return@mapNotNull null
            val coreSnippet = hit["snippet"]?.jsonPrimitive?.contentOrNull.orEmpty()
            val local = firstLocalHit(doc, query)
            CrossDraftHit(
                draftId = id,
                draftTitle = doc.title,
                blockId = local?.blockId.orEmpty(),
                snippet = local?.snippet ?: coreSnippet,
                count = local?.count ?: 1
            )
        }
        return CrossDraftResult(
            hits = hits,
            draftCount = hits.map { it.draftId }.distinct().size,
            totalHits = result["total"]?.jsonPrimitive?.intOrNull ?: hits.size,
            truncated = result["truncated"]?.jsonPrimitive?.contentOrNull == "true",
            source = SearchSource.CORE
        )
    }

    /**
     * D2 命中高亮：复用 [FindReplace.pattern]，保证高亮位置与查找语义完全一致。
     * 返回**闭区间**列表（首尾均含）；重叠区间合并，相邻但不相交的不合并；空 query 返回空。
     */
    fun highlightRanges(
        snippet: String,
        query: String,
        regex: Boolean = false,
        ignoreCase: Boolean = true,
        wholeWord: Boolean = false
    ): List<IntRange> {
        val re = FindReplace.pattern(query, regex, ignoreCase, wholeWord) ?: return emptyList()
        val raw = re.findAll(snippet)
            .filter { it.range.last >= it.range.first }
            .map { it.range.first..it.range.last }
            .toList()
        if (raw.isEmpty()) return emptyList()
        val merged = mutableListOf<IntRange>()
        for (range in raw) {
            val last = merged.lastOrNull()
            if (last != null && range.first <= last.last) {
                merged[merged.lastIndex] = last.first..maxOf(last.last, range.last)
            } else {
                merged += range
            }
        }
        return merged
    }

    /** core 的命中只有文档级定位；块级 id/snippet 在这里用同一 substring 语义补齐。 */
    private fun firstLocalHit(doc: CrossDraftDoc, query: String): CrossDraftHit? {
        val re = FindReplace.pattern(query, false, true, false) ?: return null
        for (block in doc.blocks) {
            val text = block.textOrNull("text") ?: continue
            val matches = re.findAll(text).toList()
            if (matches.isEmpty()) continue
            val first = matches.first()
            val from = (first.range.first - 20).coerceAtLeast(0)
            val to = (first.range.last + 1 + 20).coerceAtMost(text.length)
            return CrossDraftHit(
                draftId = doc.id,
                draftTitle = doc.title,
                blockId = block.blockId(),
                snippet = text.substring(from, to).trim(),
                count = matches.size
            )
        }
        return null
    }
}
