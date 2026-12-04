package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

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

data class CrossDraftResult(
    val hits: List<CrossDraftHit>,
    val draftCount: Int,
    val totalHits: Int,
    val truncated: Boolean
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
                    snippet = text.substring(from, to).replace("\n", " "),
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
}
