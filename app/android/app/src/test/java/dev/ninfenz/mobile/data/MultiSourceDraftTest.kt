package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A2 V1：多源合并（每源一段、跳过空源、顺序稳定）。 */
class MultiSourceDraftTest {

    @Test
    fun mergesSourcesInOrderWithHeadings() {
        val merged = MultiSourceDraft.merge(
            listOf(
                MultiSourceDraft.Source("访谈", "第一段内容。"),
                MultiSourceDraft.Source("", "第二段内容。"),
                MultiSourceDraft.Source("空源", "   "),
            )
        )
        assertTrue(merged.startsWith("## 访谈"))
        assertTrue(merged.contains("## 来源 2"))
        assertTrue(merged.contains("第一段内容。"))
        assertTrue(merged.contains("第二段内容。"))
        assertTrue("空源不能出现", !merged.contains("空源"))
        assertEquals(2, MultiSourceDraft.parts(
            listOf(
                MultiSourceDraft.Source("a", "x"),
                MultiSourceDraft.Source("b", " "),
                MultiSourceDraft.Source("c", "y"),
            )
        ))
    }

    @Test
    fun allBlankMergesToEmpty() {
        assertEquals("", MultiSourceDraft.merge(listOf(MultiSourceDraft.Source("a", " "))))
    }
}
