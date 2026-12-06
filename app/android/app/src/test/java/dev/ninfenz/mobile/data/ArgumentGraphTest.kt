package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A3 V2：论证图（主张=标题，论据=标题下的引用/列表/段落；悬空照实计）。 */
class ArgumentGraphTest {

    private fun block(id: String, type: String, text: String, level: Int? = null): JsonObject =
        buildJsonObject {
            put("id", id); put("type", type); put("text", text)
            if (level != null) put("level", level)
        }

    private fun blocks() = listOf(
        block("b_00", "paragraph", "引言不算主张"),
        block("b_01", "heading", "主张一", 1),
        block("b_02", "paragraph", "论据段落"),
        block("b_03", "quote", "引文论据"),
        block("b_04", "heading", "主张二", 1),
        block("b_05", "code", "code 不算论据"),
    )

    @Test
    fun linksEvidenceToPrecedingHeading() {
        val graph = ArgumentGraph.build(blocks())
        assertEquals(2, graph.claims.size)
        assertEquals("主张一", graph.claims[0].title)
        assertEquals(listOf("b_02", "b_03"), graph.claims[0].evidence)
        assertTrue("主张二没有论据", graph.claims[1].evidence.isEmpty())
        assertEquals(1, graph.orphans)
        assertEquals(2, graph.evidenceCount)
    }

    @Test
    fun emptyDraftIsEmptyGraph() {
        val graph = ArgumentGraph.build(emptyList())
        assertTrue(graph.isEmpty)
        assertEquals(0, graph.orphans)
    }
}

/** A3 V2：节奏分析（按标题分节看句长分布；单句节不计分）。 */
class RhythmAnalysisTest {

    private fun block(id: String, type: String, text: String, level: Int? = null) = buildJsonObject {
        put("id", id); put("type", type); put("text", text)
        if (level != null) put("level", level)
    }

    @Test
    fun unevenSentencesScoreLowerThanEvenOnes() {
        val even = listOf(
            block("b_01", "heading", "节", 1),
            block("b_02", "paragraph", "第一句长度差不多。第二句长度差不多。第三句长度差不多。"),
        )
        val uneven = listOf(
            block("b_01", "heading", "节", 1),
            block("b_02", "paragraph", "短。这一句非常非常长而且一直都不结束直到读者开始怀疑人生。适中一点。"),
        )
        val evenScore = RhythmAnalysis.analyze(even).score!!
        val unevenScore = RhythmAnalysis.analyze(uneven).score!!
        assertTrue("长短差异大应更低：$evenScore vs $unevenScore", evenScore > unevenScore)
        assertEquals(1, RhythmAnalysis.analyze(even).sections.size)
    }

    @Test
    fun singleSentenceSectionHasNoScore() {
        val report = RhythmAnalysis.analyze(listOf(
            block("b_01", "heading", "节", 1),
            block("b_02", "paragraph", "只有一句。"),
        ))
        assertEquals(null, report.sections.single().score)
        assertEquals(null, report.score)
    }
}

/** A3 V2：可解释评分（错误/警告/节奏/覆盖，逐项带理由）。 */
class QualityScoreTest {

    private fun issue(severity: String) =
        QualityIssue(code = "Q", severity = severity, kind = "rule", blockId = "b_01", message = "m")

    @Test
    fun deductionsAreItemizedAndCapped() {
        val result = QualityScore.compute(
            issues = listOf(issue("error"), issue("error"), issue("warn")),
            blocks = emptyList(),
            coverageMissing = 2,
        )
        assertEquals(100 - 20 - 3 - 10, result.score)
        assertTrue(result.components.any { it.label == "错误" && it.delta == -20 })
        assertTrue(result.components.any { it.label == "警告" && it.delta == -3 })
        assertTrue(result.components.any { it.label == "覆盖" && it.delta == -10 })
        assertEquals(result.deductions, result.components.sumOf { it.delta })
    }

    @Test
    fun cleanDraftScoresHundredWithNoComponents() {
        val result = QualityScore.compute(emptyList(), emptyList())
        assertEquals(100, result.score)
        assertTrue(result.components.isEmpty())
    }
}
