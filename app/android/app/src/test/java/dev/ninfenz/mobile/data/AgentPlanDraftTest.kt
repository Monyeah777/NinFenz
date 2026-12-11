package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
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
            steps = listOf(AgentStepInput("read_draft"), AgentStepInput("read_draft")),
            scopes = listOf("draft")
        )!!
        assertEquals("nf-agent-plan/1", plan["schema"]!!.jsonPrimitive.content)
        assertTrue(AgentPolicy.validate(plan).isEmpty())
        assertEquals(2, (plan["steps"] as JsonArray).size)
    }

    @Test
    fun blankOrUnknownInputRejected() {
        assertNull(AgentPlanDraft.build(" ", listOf(AgentStepInput("read_draft")), listOf("draft")))
        assertNull(AgentPlanDraft.build("g", emptyList(), listOf("draft")))
        assertNull(AgentPlanDraft.build("g", listOf(AgentStepInput("read_draft")), emptyList()))
        assertNull(AgentPlanDraft.build("g", listOf(AgentStepInput("not_a_tool")), listOf("draft")))
    }

    @Test
    fun networkStepWithoutScopeAsksForApproval() {
        val plan = AgentPlanDraft.build(
            goal = "联网",
            steps = listOf(AgentStepInput("suggest_outline")),
            scopes = listOf("draft"),
            mode = "co_pilot"
        )!!
        assertTrue(AgentPolicy.validate(plan).isEmpty())
        assertEquals(listOf("s1"), AgentPolicy.approvals(plan))
    }

    @Test
    fun effectAndRiskComeFromRegistry() {
        val plan = AgentPlanDraft.build(
            goal = "删除",
            steps = listOf(AgentStepInput("delete_draft")),
            scopes = listOf("draft")
        )!!
        val step = (plan["steps"] as JsonArray)[0] as JsonObject
        assertEquals("write", step["effect"]!!.jsonPrimitive.content)
        assertEquals("R3", step["risk"]!!.jsonPrimitive.content)
        assertEquals("false", step["reversible"]!!.jsonPrimitive.content)
    }
}
