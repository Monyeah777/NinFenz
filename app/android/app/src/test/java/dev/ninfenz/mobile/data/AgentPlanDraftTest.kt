package dev.ninfenz.mobile.data

import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AgentPlanDraftTest {
    @Test
    fun buildsValidReadOnlyPlan() {
        val plan = AgentPlanDraft.build(
            goal = "整理结构",
            steps = listOf(AgentStepInput("draft.read"), AgentStepInput("draft.read")),
            scopes = listOf("draft")
        )!!
        assertEquals("nf-agent-plan/1", plan["schema"]!!.jsonPrimitive.content)
        assertTrue(AgentPolicy.validate(plan).isEmpty())
        assertEquals(2, (plan["steps"] as kotlinx.serialization.json.JsonArray).size)
    }

    @Test
    fun blankInputRejected() {
        assertNull(AgentPlanDraft.build(" ", listOf(AgentStepInput("x")), listOf("draft")))
        assertNull(AgentPlanDraft.build("g", emptyList(), listOf("draft")))
        assertNull(AgentPlanDraft.build("g", listOf(AgentStepInput("x")), emptyList()))
    }

    @Test
    fun networkStepWithoutScopeIsDeniedByPolicy() {
        val plan = AgentPlanDraft.build(
            goal = "联网",
            steps = listOf(AgentStepInput("web.search", effect = "network")),
            scopes = listOf("draft")
        )!!
        assertTrue(AgentPolicy.validate(plan).any { it.code == "NF-AG-006" })
    }
}
