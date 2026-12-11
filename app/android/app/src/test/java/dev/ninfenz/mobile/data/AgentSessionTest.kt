package dev.ninfenz.mobile.data

import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** 会话态归约：执行结局 → UI 状态；审批不清空计划、完成可再跑。 */
class AgentSessionTest {

    private fun trace() = buildJsonObject { put("schema", "nf-agent-trace/2") }

    private fun plan() = buildJsonObject {
        put("schema", "nf-agent-plan/1")
        put("id", "ap_session")
        put("goal", "g")
        put("mode", "co_pilot")
        put("steps", kotlinx.serialization.json.buildJsonArray {
            add(buildJsonObject {
                put("id", "s1")
                put("tool", "read_draft")
                put("args", buildJsonObject { })
                put("effect", "read")
                put("risk", "R0")
                put("reversible", true)
            })
        })
        put("budget", buildJsonObject { put("max_steps", 1); put("max_tokens", 10); put("max_seconds", 10) })
        put("permissions", buildJsonObject {
            put("profile", "co_pilot")
            put("scopes", kotlinx.serialization.json.buildJsonArray { add(kotlinx.serialization.json.JsonPrimitive("draft")) })
        })
        put("status", "planned")
    }

    @Test
    fun plannedExposesPlanAndDecisions() {
        val state = AgentSession.planned(plan(), emptyList())
        assertEquals("planned", state.status)
        assertEquals("ap_session", state.planId)
        assertTrue(state.canRun)
    }

    @Test
    fun awaitingApprovalBlocksRun() {
        val state = AgentSession.applied(
            AgentSession.planned(plan(), emptyList()),
            AgentRunOutcome.AwaitingApproval(trace(), 1, "s2", "export")
        )
        assertEquals("awaiting", state.status)
        assertEquals(1, state.nextStep)
        assertFalse(state.canRun)
        assertEquals("export", state.pending?.tool)
    }

    @Test
    fun approvalResolvedKeepsPlanAndUnblocks() {
        val awaiting = AgentSession.applied(
            AgentSession.planned(plan(), emptyList()),
            AgentRunOutcome.AwaitingApproval(trace(), 0, "s1", "export")
        )
        val resolved = AgentSession.approvalResolved(awaiting)
        assertNull(resolved.pending)
        assertTrue(resolved.canRun)
        assertEquals("ap_session", resolved.planId)
    }

    @Test
    fun completedCarriesArtifacts() {
        val state = AgentSession.applied(
            AgentSession.planned(plan(), emptyList()),
            AgentRunOutcome.Completed(trace(), listOf("draft:d1"))
        )
        assertEquals("done", state.status)
        assertEquals(listOf("draft:d1"), state.artifacts)
        assertTrue(state.canRun)
    }

    @Test
    fun failuresAndPausesMapToStatus() {
        val base = AgentSession.planned(plan(), emptyList())
        assertEquals("failed", AgentSession.applied(base, AgentRunOutcome.Denied(trace(), 0, "s1", "delete_draft", "NF-AG-008", "x")).status)
        assertEquals("failed", AgentSession.applied(base, AgentRunOutcome.Failed(trace(), 0, "NF-EXEC-005", "x")).status)
        assertEquals("paused", AgentSession.applied(base, AgentRunOutcome.BudgetExceeded(trace(), "超预算")).status)
        val paused = AgentSession.applied(base, AgentRunOutcome.Paused(trace(), 1))
        assertEquals("paused", paused.status)
        assertEquals(1, paused.nextStep)
        assertEquals("idle", AgentSession.applied(base, AgentRunOutcome.Cancelled(trace(), 1)).status)
    }

    @Test
    fun noteKeepsStatus() {
        val state = AgentSession.note(AgentSession.planned(plan(), emptyList()), "提示")
        assertEquals("提示", state.message)
        assertEquals("planned", state.status)
    }
}
