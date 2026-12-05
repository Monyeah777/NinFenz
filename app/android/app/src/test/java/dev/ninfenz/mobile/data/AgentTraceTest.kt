package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AgentTraceTest {
    private fun plan(scopes: List<String>, effect: String = "read", risk: String = "R0") = buildJsonObject {
        put("schema", "nf-agent-plan/1")
        put("id", "ap_demo")
        put("goal", "整理稿子")
        put("mode", "suggest")
        put("budget", buildJsonObject { put("max_steps", 5); put("max_tokens", 999); put("max_seconds", 60) })
        put("permissions", buildJsonObject {
            put("profile", "suggest")
            put("scopes", buildJsonArray { scopes.forEach { add(JsonPrimitive(it)) } })
        })
        put("steps", buildJsonArray {
            repeat(2) { i ->
                add(buildJsonObject {
                    put("id", "s${i + 1}")
                    put("tool", "draft.read")
                    put("args", buildJsonObject { })
                    put("effect", effect)
                    put("risk", risk)
                    put("reversible", true)
                })
            }
        })
        put("status", "planned")
    }

    @Test
    fun traceRecordsAllowedAndDeniedSteps() {
        val allowed = AgentTraceBuilder.build(plan(listOf("draft")))
        assertEquals(2, allowed.allowed)
        assertEquals(0, allowed.denied)
        assertTrue(allowed.ok)

        val denied = AgentTraceBuilder.build(plan(listOf("draft"), effect = "network"))
        assertEquals(0, denied.allowed)
        assertEquals(2, denied.denied)
        assertFalse(denied.ok)
    }

    @Test
    fun replayShowsPrefixOnly() {
        val trace = AgentTraceBuilder.build(plan(listOf("draft")))
        assertEquals(0, AgentReplay.visible(trace, 0).size)
        assertEquals(1, AgentReplay.visible(trace, 1).size)
        assertEquals(2, AgentReplay.visible(trace, 99).size)
    }

    @Test
    fun storeRoundTrip() {
        val dir = Files.createTempDirectory("nf-agent-trace").toFile()
        val store = AgentTraceStore(dir)
        val trace = AgentTraceBuilder.build(plan(listOf("draft")))
        store.save(trace)
        val loaded = store.load("ap_demo")!!
        assertEquals(trace.planId, loaded.planId)
        assertEquals(trace.events.size, loaded.events.size)
        assertEquals(1, store.list().size)
    }
}
