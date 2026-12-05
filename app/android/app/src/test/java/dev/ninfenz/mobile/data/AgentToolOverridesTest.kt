package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AgentToolOverridesTest {
    @Test
    fun roundTripAndCycle() {
        val dir = Files.createTempDirectory("nf-agent-overrides").toFile()
        val store = AgentToolOverrides(dir)
        assertTrue(store.load().isEmpty())
        assertEquals(AgentDecision.ALLOW, store.cycle("delete_draft"))
        assertEquals(AgentDecision.ASK, store.cycle("delete_draft"))
        assertEquals(AgentDecision.DENY, store.cycle("delete_draft"))
        assertEquals(AgentDecision.ALLOW, store.cycle("delete_draft"))
        assertEquals(AgentDecision.ALLOW, AgentToolOverrides(dir).load()["delete_draft"])
        store.clear("delete_draft")
        assertTrue(store.load().isEmpty())
    }

    @Test
    fun corruptFileFailsClosed() {
        val dir = Files.createTempDirectory("nf-agent-overrides-bad").toFile()
        java.io.File(dir, "agent-tool-overrides.json").writeText("{bad", Charsets.UTF_8)
        assertTrue(AgentToolOverrides(dir).load().isEmpty())
    }
}
