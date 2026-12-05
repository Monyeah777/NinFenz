package dev.ninfenz.mobile.data

import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Test

class AgentMetricsTest {
    private fun task(status: String, withSnapshot: Boolean = false) = AgentTask(
        planId = "ap",
        plan = buildJsonObject { put("schema", "nf-agent-plan/1") },
        status = status,
        reason = null,
        createdAt = 0,
        snapshot = if (withSnapshot) mapOf("d1" to buildJsonObject { }) else emptyMap()
    )

    @Test
    fun aggregatesStatusesAndApprovals() {
        val trace = buildJsonObject {
            put("schema", "nf-agent-trace/2")
            put("events", buildJsonArray {
                add(buildJsonObject { put("type", "approval"); put("at", 0) })
                add(buildJsonObject { put("type", "approval"); put("at", 1) })
                add(buildJsonObject { put("type", "tool_result"); put("at", 2) })
            })
        }
        val metrics = AgentMetrics.from(
            listOf(task("done", true), task("failed"), task("done")),
            listOf(trace)
        )
        assertEquals(3, metrics.tasks)
        assertEquals(2, metrics.done)
        assertEquals(1, metrics.failed)
        assertEquals(2, metrics.approvals)
        assertEquals(66, metrics.successRate)
        assertEquals(1, metrics.undoable)
    }

    @Test
    fun emptyIsZero() {
        val metrics = AgentMetrics.from(emptyList(), emptyList())
        assertEquals(0, metrics.tasks)
        assertEquals(0, metrics.successRate)
    }
}
