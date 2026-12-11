package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** B4 V2：多形态一致校验（事实点 + 禁词），确定性、可解释。 */
class VariantFactsTest {

    private val base = "2026 年的报告说「灯灭了」，NF 团队在 90% 的场景下选择回头。"

    @Test
    fun extractsNumbersQuotedTermsAndLatinWords() {
        val facts = VariantFacts.factsOf(base)
        assertTrue("数字", facts.contains("2026"))
        assertTrue("百分比", facts.contains("90%"))
        assertTrue("引号专名", facts.contains("灯灭了"))
        assertTrue("拉丁词", facts.contains("NF"))
    }

    @Test
    fun reportsMissingFactsAndBannedHits() {
        val reports = VariantFacts.check(
            base,
            listOf(
                "summary" to "2026 年的报告说灯灭了。",          // 丢 90% / NF / 引号（引号内的「灯灭了」仍在文本里）
                "qa" to base,
                "cards" to "NF 团队记录。"
            ),
            banned = listOf("回头")
        ).associateBy { it.variantId }

        assertTrue("summary 缺事实", reports.getValue("summary").missingFacts.isNotEmpty())
        assertTrue("cards 缺事实更多", reports.getValue("cards").missingFacts.size > reports.getValue("summary").missingFacts.size)
        assertTrue("qa 事实齐全", reports.getValue("qa").missingFacts.isEmpty())
        assertTrue("禁词命中", reports.getValue("qa").bannedHits.contains("回头"))
        assertFalse("qa 有禁词不算干净", reports.getValue("qa").clean)
        assertEquals(listOf("qa"), reports.filterValues { it.bannedHits.isNotEmpty() }.keys.toList())
    }

    @Test
    fun emptyVariantIsSkippedRatherThanReportedAsLoss() {
        val report = VariantFacts.check(base, listOf("summary" to "   ")).single()
        assertTrue(report.missingFacts.isEmpty())
        assertTrue(report.clean)
    }
}
