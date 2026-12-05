package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AgentMemoryTest {
    @Test
    fun loadsStyleTermsAndRecentCommands() {
        val dir = Files.createTempDirectory("nf-agent-memory").toFile()
        StyleStore(dir).save(
            StyleProfile(
                id = "s_1",
                name = "报告体",
                tone = "formal",
                person = "third",
                banned = listOf("显然"),
                glossary = listOf("术语" to listOf("term"))
            )
        )
        CommandHistoryStore(dir).record("export")
        val memory = AgentMemory(dir).load()
        assertEquals("报告体", memory.styleName)
        assertEquals(1, memory.banned)
        assertEquals(1, memory.terms)
        assertTrue(memory.recentCommands.contains("export"))
    }

    @Test
    fun emptyStoreIsEmpty() {
        val dir = Files.createTempDirectory("nf-agent-memory-empty").toFile()
        val memory = AgentMemory(dir).load()
        assertTrue(memory.empty)
        assertEquals("", AgentMemory(dir).summary())
    }
}
