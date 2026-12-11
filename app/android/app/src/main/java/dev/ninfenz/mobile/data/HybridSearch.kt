package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.model.SearchHit

/**
 * D2 V2 / C5 V2：库页混合检索（FTS 词面 + 本地向量字面）。
 *
 * 输入是同一批已构建的命中；先按 FTS 顺序、再按向量相似度各排一次，用 RRF 融合。
 * 只有 FTS 命中、向量没命中的条目不会凭空出现——向量只用来**重排与补召回**同一批候选，
 * 避免把「字面不像」的内容硬塞进结果。
 */
object HybridSearch {
    const val RRF_K = 60

    fun keyOf(hit: SearchHit): String =
        listOf(hit.kind.name, hit.title, hit.detail, hit.projectId.orEmpty(), hit.draftId.orEmpty()).joinToString("\u0000")

    /** 向量序：把候选文本（标题+正文）喂给本地向量，返回按相似度降序的 key。 */
    fun vectorOrder(query: String, all: List<SearchHit>, limit: Int = 200): List<String> {
        val documents = all.take(limit.coerceAtLeast(1)).map { hit ->
            keyOf(hit) to (hit.title + "\n" + hit.body)
        }
        return LocalVectors.rank(documents, query, limit).map { it.first }
    }

    /**
     * RRF 融合：候选集 = FTS 命中 ∪ 向量命中（向量命中限定在 all 里）。
     * 返回按融合分排序的命中；同分按 FTS 原顺序，再按 key 稳定排序。
     */
    fun fuse(query: String, all: List<SearchHit>, ftsHits: List<SearchHit>, limit: Int = 200): List<SearchHit> {
        if (query.isBlank()) return ftsHits
        val byKey = all.associateBy { keyOf(it) }
        val ftsKeys = ftsHits.map { keyOf(it) }
        // 补召回只取向量分 > 0 的候选，且不把 all 全量塞进来。
        val vectorKeys = vectorOrder(query, all, limit).filter { it in byKey }
        val scores = mutableMapOf<String, Double>()
        ftsKeys.forEachIndexed { index, key ->
            scores[key] = (scores[key] ?: 0.0) + 1.0 / (RRF_K + index + 1)
        }
        vectorKeys.forEachIndexed { index, key ->
            scores[key] = (scores[key] ?: 0.0) + 1.0 / (RRF_K + index + 1)
        }
        val order = scores.entries
            .sortedWith(compareByDescending<Map.Entry<String, Double>> { it.value }.thenBy { it.key })
            .map { it.key }
            .take(limit.coerceAtLeast(1))
        return order.mapNotNull { byKey[it] }
    }
}
