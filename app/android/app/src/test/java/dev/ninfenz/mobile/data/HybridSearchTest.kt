package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.model.SearchHit
import dev.ninfenz.mobile.model.SearchKind
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** D2 V2 / C5 V2：库页混合检索（FTS + 本地向量 RRF 融合）。 */
class HybridSearchTest {

    private fun hit(kind: SearchKind, title: String, body: String = "", draftId: String? = null) =
        SearchHit(kind = kind, title = title, detail = "", body = body, draftId = draftId)

    @Test
    fun bothSourcesOutrankSingleSource() {
        val both = hit(SearchKind.DRAFT, "灯光", "夜里的灯灭了，她回头。", "d1")
        val lexicalOnly = hit(SearchKind.SECTION, "规格章节", "灯", null)
        val all = listOf(lexicalOnly, both)
        val fused = HybridSearch.fuse("灯灭了", all, listOf(both, lexicalOnly), limit = 10)
        assertTrue("两路都命中的应排在只有词面的前面", fused.first() == both)
        assertTrue("候选不能丢", fused.size == 2)
    }

    @Test
    fun blankQueryKeepsLexicalOrder() {
        val a = hit(SearchKind.DRAFT, "甲")
        val b = hit(SearchKind.DRAFT, "乙")
        assertEquals(listOf(a, b), HybridSearch.fuse("", listOf(a, b), listOf(a, b)))
    }

    @Test
    fun vectorOnlyCandidatesComeFromSamePoolAndRespectLimit() {
        val a = hit(SearchKind.DRAFT, "灯下", "灯下黑。", "d1")
        val b = hit(SearchKind.DRAFT, "雨夜", "雨落在屋檐上。", "d2")
        val c = hit(SearchKind.ASSET, "无关素材", "完全无关的内容。", null)
        val fused = HybridSearch.fuse("灯下", listOf(a, b, c), emptyList(), limit = 2)
        assertTrue("FTS 空时向量可补召回", fused.isNotEmpty())
        assertTrue("结果数受 limit 限制", fused.size <= 2)
        assertTrue("不得引入池外条目", fused.all { it in listOf(a, b, c) })
    }

    @Test
    fun keyIsStableAndDisambiguatesKinds() {
        val draft = hit(SearchKind.DRAFT, "同名", "", "d1")
        val asset = hit(SearchKind.ASSET, "同名", "", null)
        assertEquals(HybridSearch.keyOf(draft), HybridSearch.keyOf(draft))
        assertTrue("不同 kind 不能合并成同一条", HybridSearch.keyOf(draft) != HybridSearch.keyOf(asset))
    }
}
