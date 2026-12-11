package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class FindReplaceTest {
    private fun block(id: String, type: String, text: String, level: Int? = null) = JsonObject(
        buildMap {
            put("id", JsonPrimitive(id))
            put("type", JsonPrimitive(type))
            put("text", JsonPrimitive(text))
            if (level != null) put("level", JsonPrimitive(level))
        }
    )

    @Test
    fun sampleReplacementShowsContextAroundFirstMatch() {
        val blocks = listOf(block("b_01", "paragraph", "开头 cat 结尾，后面还有 cat"))
        val sample = FindReplace.sampleReplacement(blocks, "cat", "dog")!!
        assertEquals("开头 cat 结尾，后面还有 cat", sample.before)
        assertEquals("开头 dog 结尾，后面还有 cat", sample.after)
    }

    @Test
    fun sampleReplacementTreatsReplacementAsLiteralLikeReplaceAll() {
        // replaceAll 用 lambda 做字面量替换，示例必须一致：$1 不解释成捕获组。
        val blocks = listOf(block("b_01", "paragraph", "a1 b22"))
        val dollar = "$" + "1"
        val replaced = FindReplace.replaceAll(blocks, """\d+""", dollar, regex = true).first[0]["text"]!!.toString()
        assertTrue(replaced.contains(dollar))
        val sample = FindReplace.sampleReplacement(blocks, """\d+""", dollar, regex = true)!!
        assertTrue(sample.after.contains(dollar))
        assertEquals("a" + dollar, sample.after.substringBefore(" "))
        assertTrue(sample.before != sample.after)
    }

    @Test
    fun sampleReplacementReturnsNullWhenNoMatch() {
        val blocks = listOf(block("b_01", "paragraph", "正文"))
        assertEquals(null, FindReplace.sampleReplacement(blocks, "zzz", "x"))
        assertEquals(null, FindReplace.sampleReplacement(blocks, "", "x"))
    }

    @Test
    fun sampleReplacementDoesNotSplitSurrogatePairs() {
        val emoji = String(Character.toChars(0x1F600))
        val text = emoji.repeat(15) + "cat" + emoji.repeat(15)
        val sample = FindReplace.sampleReplacement(listOf(block("b_01", "paragraph", text)), "cat", "dog")!!
        assertTrue("窗口不该切开代理对", !sample.before.startsWith(Character.toChars(0xDE00).toString()))
        assertTrue(sample.after.contains("dog"))
        assertEquals(sample.before.length, sample.after.length)
    }

    @Test
    fun literalFindIsCaseInsensitive() {
        val blocks = listOf(
            block("b_01", "paragraph", "Alpha beta alpha"),
            block("b_02", "paragraph", "gamma")
        )
        val matches = FindReplace.find(blocks, "alpha")
        assertEquals(2, matches.size)
        assertEquals("b_01", matches[0].blockId)
        assertTrue(matches[0].snippet.contains("Alpha"))
    }

    @Test
    fun regexFindAndBadRegexIsEmpty() {
        val blocks = listOf(block("b_01", "paragraph", "a1 b22 c333"))
        assertEquals(3, FindReplace.find(blocks, "\\d+", regex = true).size)
        assertEquals(0, FindReplace.find(blocks, "([", regex = true).size)
        // 字面量模式下括号不是正则
        assertEquals(0, FindReplace.find(blocks, "([", regex = false).size)
    }

    @Test
    fun replaceAllOnlyChangesText() {
        val blocks = listOf(
            block("b_01", "heading", "旧标题", 2),
            block("b_02", "paragraph", "旧标题正文")
        )
        val (next, count) = FindReplace.replaceAll(blocks, "旧标题", "新标题")
        assertEquals(2, count)
        assertEquals("新标题", next[0]["text"]!!.let { (it as JsonPrimitive).content })
        assertEquals("新标题正文", next[1]["text"]!!.let { (it as JsonPrimitive).content })
        assertEquals("heading", next[0]["type"]!!.let { (it as JsonPrimitive).content })
        assertEquals(2, next[0]["level"]!!.let { (it as JsonPrimitive).content.toInt() })
    }

    @Test
    fun wholeWordSkipsSubstrings() {
        val blocks = listOf(block("b_01", "paragraph", "cat category cat. Cat"))
        assertEquals(4, FindReplace.find(blocks, "cat").size)
        assertEquals(3, FindReplace.find(blocks, "cat", wholeWord = true).size)
        assertEquals(1, FindReplace.find(blocks, "category", wholeWord = true).size)
    }

    @Test
    fun wholeWordRespectsCaseSensitivity() {
        val blocks = listOf(block("b_01", "paragraph", "Cat cat CAT"))
        assertEquals(3, FindReplace.find(blocks, "cat", wholeWord = true).size)
        assertEquals(1, FindReplace.find(blocks, "cat", ignoreCase = false, wholeWord = true).size)
    }

    @Test
    fun wholeWordReplaceOnlyStandalone() {
        val blocks = listOf(block("b_01", "paragraph", "cat category cat"))
        val (next, count) = FindReplace.replaceAll(blocks, "cat", "dog", wholeWord = true)
        assertEquals(2, count)
        assertEquals("dog category dog", next[0]["text"]!!.let { (it as JsonPrimitive).content })
    }

    @Test
    fun wholeWordWorksForRegexToo() {
        val blocks = listOf(block("b_01", "paragraph", "a1 a22 a3"))
        assertEquals(2, FindReplace.find(blocks, "a\\d", regex = true, wholeWord = true).size)
    }

    @Test
    fun replacementIsLiteralNotGroupRef() {
        val blocks = listOf(block("b_01", "paragraph", "abc"))
        val (next, _) = FindReplace.replaceAll(blocks, "abc", "$1x")
        assertEquals("$1x", next[0]["text"]!!.let { (it as JsonPrimitive).content })
    }

    @Test
    fun headingUnificationSkipsNonHeadings() {
        val blocks = listOf(
            block("b_01", "heading", "一", 1),
            block("b_02", "paragraph", "正文"),
            block("b_03", "heading", "二", 3)
        )
        val (next, changed) = FindReplace.setHeadingLevels(blocks, 2)
        assertEquals(2, changed)
        assertEquals(2, next[0]["level"]!!.let { (it as JsonPrimitive).content.toInt() })
        assertEquals(2, next[2]["level"]!!.let { (it as JsonPrimitive).content.toInt() })
        assertEquals("paragraph", next[1]["type"]!!.let { (it as JsonPrimitive).content })
    }

    @Test
    fun tenThousandBlocksFindUnderOneSecond() {
        val blocks = (1..10_000).map { i ->
            block("b_$i", "paragraph", "第 $i 段包含关键词 keyword 与其它文字。")
        }
        val start = System.nanoTime()
        val matches = FindReplace.find(blocks, "keyword")
        val elapsedMs = (System.nanoTime() - start) / 1_000_000
        assertEquals(FindReplace.MAX_MATCHES, matches.size)
        assertTrue("10k 块查找应 <1000ms，实际 ${elapsedMs}ms", elapsedMs < 1000)
    }

    @Test
    fun emptyQueryMatchesNothing() {
        val blocks = listOf(block("b_01", "paragraph", "x"))
        assertTrue(FindReplace.find(blocks, "").isEmpty())
        assertEquals(0, FindReplace.replaceAll(blocks, "", "y").second)
    }
}
