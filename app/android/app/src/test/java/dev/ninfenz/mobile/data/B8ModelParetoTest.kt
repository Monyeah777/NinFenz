package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class B8ModelParetoTest {
    private val models = listOf(
        ModelProfile("big", quality = 0.95, costPer1k = 12.0, latencyMs = 3000),
        ModelProfile("mid", quality = 0.85, costPer1k = 4.0, latencyMs = 1200),
        ModelProfile("small", quality = 0.6, costPer1k = 0.5, latencyMs = 300)
    )

    @Test
    fun picksBestQualityWithinBudget() {
        val decision = ModelPareto.choose(models, budgetPer1k = 5.0, maxLatencyMs = 2000)!!
        assertEquals("mid", decision.modelId)
        assertTrue(decision.reason.contains("quality"))
    }

    @Test
    fun fallsBackByQualityOrder() {
        val decision = ModelPareto.choose(models, budgetPer1k = 20.0)!!
        assertEquals("big", decision.modelId)
        assertEquals(listOf("mid", "small"), decision.fallback)
    }

    @Test
    fun noCandidateReturnsNull() {
        assertNull(ModelPareto.choose(models, budgetPer1k = 0.1))
        assertNull(ModelPareto.choose(models, budgetPer1k = 5.0, minQuality = 0.9))
    }

    @Test
    fun deterministicTieBreak() {
        val tied = listOf(
            ModelProfile("b", quality = 0.8, costPer1k = 1.0, latencyMs = 100),
            ModelProfile("a", quality = 0.8, costPer1k = 1.0, latencyMs = 100)
        )
        assertEquals("a", ModelPareto.choose(tied, budgetPer1k = 2.0)!!.modelId)
    }
}
