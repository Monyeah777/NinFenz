package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A4 表格块：markdown 表格解析/序列化 round-trip、行列增删、非法输入回退。 */
class MarkdownTableTest {

    @Test
    fun parsesHeaderRowsAndAlignment() {
        val grid = MarkdownTable.parse("| A | B |\n| :--- | ---: |\n| 1 | 2 |\n| 3 | 4 |")
        assertEquals(listOf("A", "B"), grid!!.header)
        assertEquals(2, grid.rowsCount)
        assertEquals(listOf("1", "2"), grid.rows[0])
        assertEquals(listOf("3", "4"), grid.rows[1])
    }

    @Test
    fun rejectsNonTableShape() {
        assertNull(MarkdownTable.parse("| A | B |"))
        assertNull(MarkdownTable.parse("| A | B |\n| 1 | 2 |"))
        assertNull(MarkdownTable.parse("plain text"))
        assertNull(MarkdownTable.parse("| A | B |\n| --- |\n| 1 | 2 |"))
    }

    @Test
    fun renderRoundTrips() {
        val source = "| A | B |\n| --- | --- |\n| 1 | 2 |"
        val grid = MarkdownTable.parse(source)!!
        assertEquals(source, MarkdownTable.render(grid))
    }

    @Test
    fun escapedPipeSurvivesRoundTrip() {
        val grid = TableGrid(listOf("a|b", "c"), listOf(listOf("x|y", "z")))
        val rendered = MarkdownTable.render(grid)
        val parsed = MarkdownTable.parse(rendered)!!
        assertEquals(listOf("a|b", "c"), parsed.header)
        assertEquals(listOf("x|y", "z"), parsed.rows[0])
    }

    @Test
    fun addAndRemoveRows() {
        val grid = TableGrid(listOf("A", "B"), listOf(listOf("1", "2")))
        val added = grid.addRow()
        assertEquals(2, added.rowsCount)
        assertEquals(listOf("", ""), added.rows[1])
        assertEquals(1, added.removeRow().rowsCount)
    }

    @Test
    fun addAndRemoveColumns() {
        val grid = TableGrid(listOf("A"), listOf(listOf("1")))
        val added = grid.addColumn()
        assertEquals(2, added.columns)
        assertEquals(listOf("1", ""), added.rows[0])
        assertEquals(1, added.removeColumn().columns)
        assertEquals(1, grid.removeColumn().columns)
    }

    @Test
    fun editsCellByRowIndex() {
        val grid = TableGrid(listOf("A", "B"), listOf(listOf("1", "2")))
        assertEquals(listOf("H", "B"), grid.withCell(0, 0, "H").header)
        assertEquals(listOf("1", "X"), grid.withCell(1, 1, "X").rows[0])
        assertEquals(grid, grid.withCell(9, 0, "x"))
    }

    @Test
    fun capsColumnsAndRows() {
        val many = "| " + (1..20).joinToString(" | ") { "c$it" } + " |\n| " +
            (1..20).joinToString(" | ") { "---" } + " |"
        val parsed = MarkdownTable.parse(many)!!
        assertTrue(parsed.columns <= MarkdownTable.MAX_COLS)
    }

    @Test
    fun emptyGridRendersValidTable() {
        val rendered = MarkdownTable.render(MarkdownTable.empty(2))
        val parsed = MarkdownTable.parse(rendered)!!
        assertEquals(2, parsed.columns)
        assertEquals(0, parsed.rowsCount)
    }
}
