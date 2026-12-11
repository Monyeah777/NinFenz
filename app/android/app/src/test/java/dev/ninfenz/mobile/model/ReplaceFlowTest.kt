package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 替换结果三分类：别把冲突当失败，也别把失败当冲突去问人。 */
class ReplaceFlowTest {

    private fun candidate() = ModuleCandidate(
        id = "mod-qa", version = "1.0.0", title = "问答体", kind = "section",
        score = 1, reason = "", hitTerms = emptyList(), signals = emptyList()
    )

    private fun ok(result: JsonObject) = CoreResponse.ok(result)

    @Test
    fun successWithPlanIsMerged() {
        val plan = buildJsonObject { put("schema", "nf-assembly-plan/2") }
        val outcome = ReplaceFlow.classify(candidate(), ok(buildJsonObject { put("plan", plan) }))
        assertTrue(outcome is ReplaceOutcome.Merged)
    }

    @Test
    fun structuredConflictAsksForADecision() {
        val conflict = buildJsonObject {
            put("schema", "nf-plan-replace-conflict/1")
            put("conflicts", kotlinx.serialization.json.buildJsonArray {
                add(kotlinx.serialization.json.JsonPrimitive("S02"))
            })
        }
        val resp = CoreResponse(false, 1, conflict, null)
        val outcome = ReplaceFlow.classify(candidate(), resp)
        assertTrue("冲突必须走裁决分支：$outcome", outcome is ReplaceOutcome.NeedsDecision)
        assertEquals(listOf("S02"), (outcome as ReplaceOutcome.NeedsDecision).pending.conflicts)
    }

    @Test
    fun plainFailureIsNotADecision() {
        val resp = CoreResponse.failure("NF-E-005", "核心缺席", "装核心", 4)
        val outcome = ReplaceFlow.classify(candidate(), resp)
        assertTrue("普通失败不该弹裁决：$outcome", outcome is ReplaceOutcome.Failed)
        assertEquals("NF-E-005", (outcome as ReplaceOutcome.Failed).error?.code)
    }

    @Test
    fun successWithoutResultIsFailureNotSilentSuccess() {
        val outcome = ReplaceFlow.classify(candidate(), CoreResponse.ok(null))
        assertTrue(outcome is ReplaceOutcome.Failed)
    }
}
