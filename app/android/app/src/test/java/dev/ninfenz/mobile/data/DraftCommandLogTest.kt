package dev.ninfenz.mobile.data

import java.nio.file.Files
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DraftCommandLogTest {
    private fun blocks(text: String) = buildJsonArray {
        add(buildJsonObject { put("id", "b_1"); put("type", "paragraph"); put("text", text) })
    }

    @Test
    fun appendsAndReplaysBlockSnapshots() {
        val dir = Files.createTempDirectory("nf-command-log").toFile()
        val log = DraftCommandLog(dir)
        log.append("d1", 1, blocks("甲"), at = 1)
        log.append("d1", 2, blocks("乙"), at = 2)
        assertEquals(2, log.list("d1").size)
        assertEquals("甲", ((log.blocksAt("d1", 0)!![0]).let { it as kotlinx.serialization.json.JsonObject })["text"].toString().trim('"'))
        assertNotEquals(log.digestAt("d1", 0), log.digestAt("d1", 1))
        assertNull(log.blocksAt("d1", 9))
    }

    @Test
    fun keepsOnlyLastNCommands() {
        val dir = Files.createTempDirectory("nf-command-log-limit").toFile()
        val log = DraftCommandLog(dir, limit = 3)
        repeat(5) { index -> log.append("d1", index + 1, blocks("第${index}版")) }
        val commands = log.list("d1")
        assertEquals(3, commands.size)
        assertEquals(3, commands.first()["seq"]!!.let { (it as kotlinx.serialization.json.JsonPrimitive).content.toInt() })
    }

    @Test
    fun clearRemovesLog() {
        val dir = Files.createTempDirectory("nf-command-log-clear").toFile()
        val log = DraftCommandLog(dir)
        log.append("d1", 1, blocks("甲"))
        log.clear("d1")
        assertTrue(log.list("d1").isEmpty())
    }
}
