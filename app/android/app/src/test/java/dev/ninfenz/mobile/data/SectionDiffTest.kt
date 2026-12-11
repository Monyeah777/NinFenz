package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SectionDiffTest {
    private val base = """
        # 标题

        ## 开场

        旧开场正文。

        ## 收束

        结尾不动。
    """.trimIndent()

    private val replaced = base.replace("旧开场正文。", "新开场正文。")

    @Test
    fun lineDiffMarksRemovedAndAddedLines() {
        val diff = SectionDiff.lineDiff("甲\n乙\n丙", "甲\n乙丙\n丙")
        assertEquals(DiffSegment(SectionDiff.REMOVE, "乙"), diff[1])
        assertEquals(DiffSegment(SectionDiff.ADD, "乙丙"), diff[2])
    }

    @Test
    fun lineDiffCoalescesAdjacentOps() {
        val diff = SectionDiff.lineDiff("a\nb\nc", "x\nc")
        assertEquals(SectionDiff.REMOVE, diff[0].op)
        assertEquals("a\nb", diff[0].text)
        assertEquals(DiffSegment(SectionDiff.ADD, "x"), diff[1])
        assertEquals(DiffSegment(SectionDiff.SAME, "c"), diff[2])
    }

    @Test
    fun headingLinesIgnoreFencedCode() {
        val md = "# 真标题\n\n```\n# 代码里的井号\n```\n\n## 二级"
        assertEquals(listOf(0 to 1, 6 to 2), MarkdownSection.headingLines(md))
    }

    @Test
    fun sectionSliceStopsAtSameLevelHeading() {
        val section = MarkdownSection.slice(base, "## 开场", 2)
        assertEquals("## 开场\n\n旧开场正文。\n", section)
        assertNull(MarkdownSection.slice(base, "## 不存在", 2))
    }

    @Test
    fun outsideEqualDetectsTargetOnlyChange() {
        assertTrue(MarkdownSection.outsideEqual(base, replaced, "## 开场", 2))
        val suffixChanged = replaced.replace("结尾不动。", "结尾被改。")
        assertFalse(MarkdownSection.outsideEqual(base, suffixChanged, "## 开场", 2))
        assertFalse(MarkdownSection.outsideEqual(base, replaced, "## 缺席节", 2))
    }

    @Test
    fun sectionDiffComparesOnlyTheSectionText() {
        val beforeText = MarkdownSection.slice(base, "## 开场", 2).orEmpty()
        val afterText = MarkdownSection.slice(replaced, "## 开场", 2).orEmpty()
        val diff = SectionDiff.lineDiff(beforeText, afterText)
        assertTrue(diff.any { it.op == SectionDiff.REMOVE && it.text.contains("旧开场正文") })
        assertTrue(diff.any { it.op == SectionDiff.ADD && it.text.contains("新开场正文") })
        assertTrue(diff.none { it.op != SectionDiff.SAME && it.text.contains("结尾不动") })
    }
}
