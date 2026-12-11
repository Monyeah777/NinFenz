package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class QualityAutoFixTest {
    private fun block(id: String, type: String, text: String) = JsonObject(
        buildMap {
            put("id", JsonPrimitive(id))
            put("type", JsonPrimitive(type))
            put("text", JsonPrimitive(text))
        }
    )

    private fun text(block: JsonObject) = (block["text"] as JsonPrimitive).content

    private val style = StyleProfile(
        id = "s1",
        name = "风格",
        glossary = listOf("主角" to listOf("男主", "主人公"))
    )

    @Test
    fun unifiesGlossaryAliases() {
        val blocks = listOf(
            block("b_01", "paragraph", "男主走进酒馆，主人公坐下。"),
            block("b_02", "paragraph", "配角看着男主。")
        )
        val result = QualityAutoFix.apply(blocks, style)
        assertEquals(3, result.termFixes)
        assertEquals(0, result.duplicatesRemoved)
        assertEquals("主角走进酒馆，主角坐下。", text(result.blocks[0]))
        assertEquals("配角看着主角。", text(result.blocks[1]))
    }

    @Test
    fun removesDuplicateBodyBlocksButKeepsHeadings() {
        val long = "这一段足够长，用来触发重复判定，长度超过二十个字。"
        val blocks = listOf(
            block("b_01", "heading", "同标题"),
            block("b_02", "heading", "同标题"),
            block("b_03", "paragraph", long),
            block("b_04", "paragraph", long + "  ")
        )
        val result = QualityAutoFix.apply(blocks, null)
        assertEquals(1, result.duplicatesRemoved)
        assertEquals(3, result.blocks.size)
        assertEquals("b_01", (result.blocks[0]["id"] as JsonPrimitive).content)
        assertEquals("b_02", (result.blocks[1]["id"] as JsonPrimitive).content)
    }

    @Test
    fun shortTextAndHeadingsAreNotDeduped() {
        val blocks = listOf(
            block("b_01", "paragraph", "短"),
            block("b_02", "paragraph", "短")
        )
        val result = QualityAutoFix.apply(blocks, null)
        assertEquals(0, result.changed)
        assertEquals(2, result.blocks.size)
    }

    @Test
    fun nothingFixableYieldsZeroChanges() {
        val blocks = listOf(
            block("b_01", "paragraph", "短句"),
            block("b_02", "paragraph", "另一句")
        )
        val result = QualityAutoFix.apply(blocks, StyleProfile(id = "s", name = "空风格"))
        assertEquals(0, result.changed)
        assertEquals(blocks, result.blocks)
    }

    @Test
    fun noGlossaryMeansOnlyDedupe() {
        val long = "另一段同样足够长的正文，用于确认没有风格档案时也能去重。"
        val result = QualityAutoFix.apply(
            listOf(block("b_01", "paragraph", long), block("b_02", "paragraph", long)),
            StyleProfile(id = "s2", name = "无术语")
        )
        assertEquals(1, result.duplicatesRemoved)
        assertEquals(0, result.termFixes)
        assertTrue(result.changed == 1)
    }

    @Test
    fun splitsLongSentencesWhenStyleHasMax() {
        val style = StyleProfile(id = "s", name = "短句", maxSentence = 10)
        val long = "这是第一句比较长的正文内容，这是第二句同样很长的正文内容。"
        val result = QualityAutoFix.apply(listOf(block("b_01", "paragraph", long)), style)
        assertTrue(result.sentencesSplit >= 1)
        assertTrue(text(result.blocks[0]).contains("。"))
    }

    @Test
    fun removesBannedWordsAndSkipsCode() {
        val style = StyleProfile(id = "s", name = "禁词", banned = listOf("嗯"))
        val blocks = listOf(
            block("b_01", "paragraph", "嗯，好的。"),
            block("b_02", "code", "嗯，代码里的保留。")
        )
        val result = QualityAutoFix.apply(blocks, style)
        assertEquals(1, result.bannedRemoved)
        assertEquals("好的。", text(result.blocks[0]))
        assertEquals("嗯，代码里的保留。", text(result.blocks[1]))
    }

    @Test
    fun longSentenceDoesNotTouchMathOrCode() {
        val style = StyleProfile(id = "s", name = "短句", maxSentence = 5)
        val blocks = listOf(
            block("b_01", "code", "aaaa，bbbb，cccc"),
            block("b_02", "math", "aaaa，bbbb，cccc")
        )
        val result = QualityAutoFix.apply(blocks, style)
        assertEquals(0, result.sentencesSplit)
        assertEquals(blocks, result.blocks)
    }
}
