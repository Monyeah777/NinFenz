package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FindReplaceOneTest {
    private fun block(id: String, text: String) = buildJsonObject {
        put("id", id); put("type", "paragraph"); put("text", text)
    }

    private fun text(block: JsonObject) = (block["text"] as JsonPrimitive).content

    @Test
    fun replacesOnlyFirstMatchInBlockOrder() {
        val blocks = listOf(block("b_01", "cat cat"), block("b_02", "cat"))
        val (next, replaced) = FindReplace.replaceFirstIn(blocks, "cat", "dog")
        assertTrue(replaced)
        assertEquals("dog cat", text(next[0]))
        assertEquals("cat", text(next[1]))
    }

    @Test
    fun noMatchReturnsSameBlocksAndFalse() {
        val blocks = listOf(block("b_01", "无关正文"))
        val (next, replaced) = FindReplace.replaceFirstIn(blocks, "cat", "dog")
        assertFalse(replaced)
        assertEquals(blocks, next)
    }

    @Test
    fun regexAndWholeWordFollowSharedPattern() {
        val blocks = listOf(block("b_01", "a1 a2"), block("b_02", "a2"))
        val (next, replaced) = FindReplace.replaceFirstIn(
            blocks, "a\\d", "x", regex = true, wholeWord = false
        )
        assertTrue(replaced)
        assertEquals("x a2", text(next[0]))
        assertEquals("a2", text(next[1]))
    }
}
