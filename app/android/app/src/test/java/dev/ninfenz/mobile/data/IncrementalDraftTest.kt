package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A2 V2：增量重起稿（同名节且正文一致才复用；变化节重建；消失节删除）。 */
class IncrementalDraftTest {

    private fun heading(id: String, text: String) = buildJsonObject {
        put("id", id); put("type", "heading"); put("level", 1); put("text", text)
    }

    private fun paragraph(id: String, text: String) = buildJsonObject {
        put("id", id); put("type", "paragraph"); put("text", text)
    }

    private fun blocks() = listOf(
        heading("b_01", "第一章"),
        paragraph("b_02", "甲段正文"),
        heading("b_03", "第二章"),
        paragraph("b_04", "乙段正文"),
    )

    @Test
    fun unchangedSectionIsReusedAndChangedSectionRebuilt() {
        val result = IncrementalDraft.rebuild(blocks(), "# 第一章\n\n甲段正文\n\n# 第二章\n\n乙段已改")
        assertEquals(1, result.reused)
        assertEquals(1, result.regenerated)
        assertEquals(0, result.removed)
        val reusedHeading = result.blocks.first { it["text"]?.toString()?.trim('"') == "第一章" }
        assertEquals("复用块应保留旧 id", "b_01", reusedHeading["id"]?.toString()?.trim('"'))
        val changed = result.blocks.first { it["text"]?.toString()?.trim('"') == "乙段已改" }
        assertTrue("新块 id 不能与旧块撞号", changed["id"]?.toString()?.trim('"') !in listOf("b_01", "b_02", "b_03", "b_04"))
    }

    @Test
    fun removedSectionIsDropped() {
        val result = IncrementalDraft.rebuild(blocks(), "# 第一章\n\n甲段正文")
        assertEquals(1, result.reused)
        assertEquals(0, result.regenerated)
        assertEquals(1, result.removed)
        assertTrue(result.blocks.none { it["text"]?.toString()?.contains("第二章") == true })
    }

    @Test
    fun plainTextWithoutHeadingsComparesAsOneSection() {
        val previous = listOf(paragraph("b_01", "只有一段"))
        val same = IncrementalDraft.rebuild(previous, "只有一段")
        assertEquals(same.toString(), 1, same.reused)
        val changed = IncrementalDraft.rebuild(previous, "换了一段")
        assertEquals(0, changed.reused)
        assertEquals(1, changed.regenerated)
        assertEquals(0, changed.removed)
    }
}
