package dev.ninfenz.mobile.data

import org.junit.Assert.assertTrue
import org.junit.Test

class D2LocalVectorsTest {
    private val docs = listOf(
        "d1" to "排版引擎与分页",
        "d2" to "图像水印与鲁棒性",
        "d3" to "排版规则与中文断行"
    )

    @Test
    fun similarTextRanksHigher() {
        val ranked = LocalVectors.rank(docs, "排版", limit = 2).map { it.first }
        assertTrue(ranked.contains("d1"))
        assertTrue(ranked.contains("d3"))
    }

    @Test
    fun rrfPrefersBothSources() {
        val fused = LocalVectors.rrf(listOf("d2", "d1"), listOf("d1", "d2"), limit = 2)
        assertTrue(fused.contains("d1") && fused.contains("d2"))
    }

    @Test
    fun emptyQueryReturnsNothing() {
        assertTrue(LocalVectors.rank(docs, "   ").isEmpty())
    }
}
