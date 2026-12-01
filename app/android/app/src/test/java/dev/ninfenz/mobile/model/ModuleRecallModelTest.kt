package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.ModelException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** `nf-module-recall/1` 的解析判据：候选理由与缺信号必须原样带出来。 */
class ModuleRecallModelTest {

    private fun payload(): String = """
        {
          "schema": "nf-module-recall/1",
          "need_digest": "${"a".repeat(64)}",
          "pipeline": "content-assembly-pipeline",
          "assets": ["report"],
          "ranker": {"version": "ranker-v0", "digest": "${"b".repeat(64)}",
                     "weights": {"context": 450, "freq": 250, "success": 200, "recency": 100}},
          "limit": 20,
          "considered": 8,
          "eligible": 2,
          "signals_available": ["context"],
          "signals_missing": ["freq", "success", "recency"],
          "candidates": [
            {"id": "mod-brief", "version": "1.0.0", "title": "简报体", "kind": "section",
             "score": 450, "signals": ["context"], "context": 1000, "freq": 0, "success": 0,
             "recency": 0, "hits": 4, "hit_terms": ["简报", "结论"], "reason": "命中 4 个词（简报、结论）"},
            {"id": "mod-qa", "version": "1.0.0", "title": "问答体", "kind": "section",
             "score": 225, "signals": ["context"], "context": 500, "freq": 0, "success": 0,
             "recency": 0, "hits": 2, "hit_terms": ["问答"], "reason": "命中 2 个词（问答）"}
          ],
          "rejected": [
            {"id": "mod-other", "reason": "accepts.pipelines 不含 content-assembly-pipeline（也未声明 *）"}
          ]
        }
    """.trimIndent()

    @Test
    fun parsesCandidatesWithReasons() {
        val recall = ModuleRecallModel.parse(payload())
        assertEquals("ranker-v0", recall.rankerVersion)
        assertEquals(8, recall.considered)
        assertEquals(2, recall.eligible)
        assertEquals(2, recall.candidates.size)
        assertEquals("mod-brief", recall.candidates[0].id)
        assertEquals("1.0.0", recall.candidates[0].version)
        assertEquals(450, recall.candidates[0].score)
        assertTrue(recall.candidates[0].reason.contains("命中"))
        assertEquals(listOf("简报", "结论"), recall.candidates[0].hitTerms)
        assertEquals(1, recall.rejected.size)
        assertTrue(recall.rejected[0].reason.contains("accepts.pipelines"))
        assertEquals(listOf("freq", "success", "recency"), recall.signalsMissing)
    }

    @Test
    fun rejectsWrongSchema() {
        try {
            ModuleRecallModel.parse(payload().replace("nf-module-recall/1", "nf-module-recall/2"))
            fail("应当抛 ModelException")
        } catch (e: ModelException) {
            assertEquals("NF-E-001", e.code)
        }
    }

    @Test
    fun missingOptionalFieldsDoNotCrash() {
        val minimal = """
            {"schema": "nf-module-recall/1", "pipeline": "p",
             "ranker": {"version": "ranker-v0"},
             "candidates": [{"id": "mod-x", "score": 0}],
             "rejected": []}
        """.trimIndent()
        val recall = ModuleRecallModel.parse(minimal)
        assertEquals("", recall.candidates[0].title)
        assertEquals("", recall.candidates[0].reason)
        assertTrue(recall.hitTermsOf().isEmpty())
    }

    private fun ModuleRecall.hitTermsOf(): List<String> = candidates.first().hitTerms
}
