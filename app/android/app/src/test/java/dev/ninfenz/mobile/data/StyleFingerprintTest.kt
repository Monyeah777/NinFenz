package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** B7 V2：风格指纹（句长/标点/人称/连接词，确定性统计）。 */
class StyleFingerprintTest {

    @Test
    fun computesSentenceAndPunctuationStats() {
        val fp = StyleFingerprints.ofText("第一句。第二句，比较长一点点，还没到四十个字！")
        assertEquals(2, fp.sentences)
        assertTrue("平均句长应大于 5", fp.meanSentence > 5)
        assertTrue("逗号密度 > 0", fp.commaPer100 > 0)
        assertEquals(0.0, fp.longSentenceRatio, 0.0001)
    }

    @Test
    fun detectsPersonAndConnectors() {
        val mixed = StyleFingerprints.ofText("我说过。你来了。他走了。因此我们开始。")
        assertTrue("三种人称都出现 → 混用", mixed.mixedPerson)
        assertEquals("我 + 我们 = 2（我们不被我重复计）", 2, mixed.firstPerson)
        assertEquals(1, mixed.secondPerson)
        assertEquals(1, mixed.thirdPerson)
        assertEquals(1, mixed.connectors)

        val third = StyleFingerprints.ofText("他说。她也说。")
        assertFalse(third.mixedPerson)
        assertEquals("第三人称", third.dominantPerson)
    }

    @Test
    fun emptyTextIsSafe() {
        val fp = StyleFingerprints.ofText("")
        assertEquals(0, fp.sentences)
        assertEquals(0.0, fp.meanSentence, 0.0001)
        assertNull(fp.dominantPerson)
        assertFalse(fp.mixedPerson)
    }

    @Test
    fun ignoresHeadingTextWhenComputingFromBlocks() {
        val blocks = listOf(
            buildJsonObject { put("id", "b1"); put("type", "heading"); put("text", "标题很长很长很长很长很长很长") },
            buildJsonObject { put("id", "b2"); put("type", "paragraph"); put("text", "正文一句。") },
        )
        val fp = StyleFingerprints.of(blocks)
        assertEquals(1, fp.sentences)
        assertTrue(fp.meanSentence < 10)
    }
}
