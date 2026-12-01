package dev.ninfenz.mobile.model

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 计划卡映射：v2 的三种 executor、摘要短显、gate 提示、深度开关。 */
class PlanStepCardsTest {

    private val h = "a".repeat(64)

    private fun plan(granularity: String = """{"module":true,"paragraph":false,"slot":false}"""): AssemblyPlan {
        val doc = """
        {
          "schema": "nf-assembly-plan/2",
          "pipeline": {"id": "demo", "version": "2.0.0", "digest": "$h"},
          "steps": [
            {"id": "S01", "node": "N01", "stage": "N01", "executor": "module", "module": "mod-brief",
             "weight": 40, "inputs": ["text"], "outputs": ["outline"],
             "inputs_digest": "${"1".repeat(64)}"},
            {"id": "S02", "node": "N02", "stage": "N01", "executor": "operation",
             "weight": 20, "inputs": ["outline"], "outputs": ["prompt"]},
            {"id": "S03", "node": "N03", "stage": "N01", "executor": "gate",
             "weight": 10, "inputs": ["prompt"], "outputs": ["prompt"],
             "inputs_digest": "${"2".repeat(64)}",
             "gate": {"prompt": "确认提示词可用？", "block_on": "always"}}
          ],
          "modules": [{"id": "mod-brief", "version": "1.0.0"}],
          "assets": [], "slots": [],
          "output": {"form": "md", "path": "result.md"},
          "fallback": {"on_failure": "abort", "max_retries": 0},
          "settings": {"seed": 42},
          "granularity": $granularity,
          "provenance": {"graph_digest": "$h", "parent_digest": "", "revision": 0, "author": "ai"},
          "digest": "$h"
        }
        """.trimIndent()
        return PlanModel.parse(doc)
    }

    @Test
    fun mapsAllExecutors() {
        val cards = PlanStepCards.of(plan())
        assertEquals(3, cards.size)

        assertEquals("mod-brief", cards[0].label)
        assertEquals("module", cards[0].executor)
        assertEquals("11111111", cards[0].digestShort)
        assertFalse(cards[0].digestDerived)

        assertEquals("operation", cards[1].label)
        assertEquals("operation", cards[1].executor)
        assertEquals("", cards[1].digestShort)
        assertTrue("缺摘要要提示现算", cards[1].digestDerived)

        assertEquals("gate", cards[2].executor)
        assertTrue(cards[2].isGate)
        assertEquals("确认提示词可用？", cards[2].gatePrompt)
        assertEquals("22222222", cards[2].digestShort)
    }

    @Test
    fun deepGranularityIsFlagged() {
        assertFalse(PlanStepCards.deepGranularityRequested(plan()))
        assertTrue(PlanStepCards.deepGranularityRequested(
            plan("""{"module":true,"paragraph":true,"slot":false}""")
        ))
        assertTrue(PlanStepCards.deepGranularityRequested(
            plan("""{"module":true,"paragraph":false,"slot":true}""")
        ))
    }
}
