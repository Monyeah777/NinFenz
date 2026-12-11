package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SlotBlockMappingTest {
    private fun block(id: String, type: String, text: String? = "正文") = buildJsonObject {
        put("id", id)
        put("type", type)
        if (text != null) put("text", text)
    }

    @Test
    fun headingIsSkippedAndDoesNotConsumeSlot() {
        val blocks = listOf(block("b_01", "heading"), block("b_02", "paragraph"))
        val map = SlotBlockMapping.assign(blocks, listOf("SLT-01"))
        assertNull(map[0])
        assertEquals("SLT-01", map[1])
    }

    @Test
    fun multiParagraphsFollowBlockOrder() {
        val blocks = listOf(
            block("b_01", "paragraph"),
            block("b_02", "paragraph"),
            block("b_03", "paragraph")
        )
        val map = SlotBlockMapping.assign(blocks, listOf("SLT-01", "SLT-02", "SLT-03"))
        assertEquals(listOf("SLT-01", "SLT-02", "SLT-03"), blocks.indices.map { map[it] })
    }

    @Test
    fun blockWithoutTextIsSkippedAndDoesNotConsumeSlot() {
        val blocks = listOf(block("b_01", "divider", text = null), block("b_02", "paragraph"))
        val map = SlotBlockMapping.assign(blocks, listOf("SLT-01"))
        assertNull(map[0])
        assertEquals("SLT-01", map[1])
    }

    @Test
    fun exhaustedSlotsLeaveBlocksUnmapped() {
        val blocks = listOf(block("b_01", "paragraph"), block("b_02", "paragraph"))
        val map = SlotBlockMapping.assign(blocks, listOf("SLT-01"))
        assertEquals("SLT-01", map[0])
        assertNull(map[1])
    }
}
