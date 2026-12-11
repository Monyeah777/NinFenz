package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MarkdownOutlineTest {
    private val md = """
        # 总标题

        开篇段落。

        ## 第一节

        | 名称 | 值 |
        | --- | --- |
        | 甲 | 1 |
        | 乙 | 2 |

        ### 小节

        结尾。
    """.trimIndent()

    @Test
    fun tableRowsGroupIntoOneElement() {
        val elements = MarkdownOutline.elements(md)
        assertEquals(1, elements.count { it is MarkdownElement.Table })
        val table = elements.first { it is MarkdownElement.Table } as MarkdownElement.Table
        assertEquals(3, table.rows.size)
    }

    @Test
    fun headingsCarryElementIndexAndLevel() {
        val elements = MarkdownOutline.elements(md)
        val headings = MarkdownOutline.headings(elements)
        assertEquals(listOf(1, 2, 3), headings.map { it.level })
        assertEquals(listOf("总标题", "第一节", "小节"), headings.map { it.title })
        headings.forEach { heading ->
            val element = elements[heading.index]
            assertTrue(element is MarkdownElement.Single && element.block.level == heading.level)
        }
    }

    @Test
    fun emptyMarkdownHasNoHeadings() {
        assertTrue(MarkdownOutline.headings("只有一段正文。").isEmpty())
        assertTrue(MarkdownOutline.headings("").isEmpty())
    }
}
